# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""钉钉 Bot - SDK 边界..

BotInstance 实现 core.ports.MessageChannel Protocol.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import requests
from alibabacloud_dingtalk.card_1_0 import client as card_client, models as card_models
from alibabacloud_dingtalk.robot_1_0.client import Client as RobotClient
from alibabacloud_dingtalk.robot_1_0.models import (
    OrgGroupQueryHeaders,
    OrgGroupQueryRequest,
    OrgGroupSendHeaders,
    OrgGroupSendRequest,
    PrivateChatSendHeaders,
    PrivateChatSendRequest,
    RobotSendDingHeaders,
    RobotSendDingRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.contracts.intent import ReadStatusResult
from corepkg.runtime.logging import get_logger
from corepkg.runtime.trace import current_trace_id

logger = get_logger(__name__)
# E402: SDK 边界——dingtalk_token 导入放在 logger 之后，确保 token 初始化失败时能记录日志
from .dingtalk_token import DingtalkToken   # ruff: ignore[module-import-not-at-top-of-file]

# 全局 BotInstance 注册表，用于 DingtalkStreamSource 注入 DingtalkStreamClient
_BOT_INSTANCES: dict[str, "_BotInstance"] = {}

# 钉钉消息内容长度上限
_MAX_CONTENT_LENGTH: int = 2048


def _file_kind(path: str) -> str:
    ext = pathlib.Path(path).suffix.lstrip(".").lower()
    if ext in {"jpg", "jpeg", "png", "gif", "bmp", "webp"}:
        return "image"
    if ext in {"mp3", "wav", "ogg", "flac", "m4a", "aac"}:
        return "voice"
    if ext in {"mp4", "avi", "mov", "mkv", "flv", "webm"}:
        return "video"
    return "file"


class _BotInstance:
    """钉钉 Bot:OAuth2 + Robot + Webhook 通道..

    通过 platform.runtime.peer re-export,保持向后兼容.
    """

    # 测试夹具使用的占位密钥,允许一些通常为 sensitive 的字段出现在测试里.
    # Ruff S105 提示这是"硬编码密码",但它是测试 fixture 的常量值,不是真实凭据.
    _TEST_APP_SECRET = "test-only-app-secret"  # pragma: allowlist secret

    name: str = ""

    def __init__(
        self,
        *,
        name: str,
        app_key: str,
        app_secret: str,
        robot_code: str,
        conversation_windows: dict[str, str],
        webhooks: dict[str, str],
        default_window: str | None = None,
        # 新增配置参数
        card_templates: dict[str, str] | None = None,
        ding_rate_limit: int = 10,
        private_chat_enabled: bool = True,
    ) -> None:
        self.name = name
        self._robot_code = robot_code
        self._windows = conversation_windows
        self._webhooks = webhooks
        # 新增配置
        self._card_templates = card_templates or {}
        self._ding_rate_limit = ding_rate_limit
        self._private_chat_enabled = private_chat_enabled

        if default_window is not None:
            # oc_ 开头：纯私聊场景，只验证格式（私聊用 open_conversation_id）
            if default_window.startswith("oc_"):
                self._default_window: str = default_window
            # 非 oc_ 开头：群聊场景，需要同时在 conversation_windows 和 webhooks 中
            elif default_window not in conversation_windows:
                msg = (
                    f"bot={name} default_window={default_window!r} 不在 "
                    f"conversation_windows 里"
                )
                raise ValueError(msg)
            elif default_window not in webhooks:
                msg = (
                    f"bot={name} default_window={default_window!r} 不在 webhooks 里"
                )
                raise ValueError(msg)
            else:
                self._default_window = default_window
        else:
            # 没有指定 default_window：分层选择
            if conversation_windows and webhooks:
                # 群聊优先
                keys = list(conversation_windows.keys())
                self._default_window = keys[0]
            elif conversation_windows:
                # 只有私聊场景（只有 conversation_windows，没有 webhooks）
                keys = list(conversation_windows.keys())
                self._default_window = keys[0]
            elif private_chat_enabled:
                # 纯私聊，没有任何预配置，default_window 留空（运行时动态获取）
                self._default_window = ""
            else:
                msg = f"bot={name} 至少需要一个 conversation_windows 或 private_chat_enabled=True"
                raise ValueError(msg)
        self._token = DingtalkToken(app_key=app_key, app_secret=app_secret)
        self._session = requests.Session()
        # 访问 _sdk_config 是必要的,因为 SDK 需要此配置对象
        self._robot_client = RobotClient(self._token._sdk_config)
        # 卡片 SDK 客户端（懒加载）
        self._card_client: card_client.Client | None = None
        # DingtalkStream 客户端引用（用于 CardReplier 发送卡片）
        self._dingtalk_stream_client: Any = None
        # Ding 频率限制状态
        self._ding_sent_count: int = 0
        self._ding_window_start: float = 0.0

        # 注册到全局注册表（供 DingtalkStreamSource 查找并注入）
        _BOT_INSTANCES[name] = self

    def _resolve_window(self, window: str | None) -> str:
        """将 window 解析为可路由的标识.

        window 可能的来源:
        - reply_to 复合编码: ``"session:url|cid:xxx"`` / ``"session:url|p2p:xxx"``
        - reply_to 编码的会话 ID: ``"cid:xxx"`` (群聊) / ``"p2p:xxx"`` (私聊)
        - legacy ``"oc_xxx"`` (私聊 open_conversation_id)
        - 群名 (配置的 conversation_windows key, 如 "老8测试群")
        - 原始 conversationId (配置的 conversation_windows value, 反查)

        Returns:
            解析后的 window 字符串 (带前缀的直接透传, 群名原样返回).

        Raises:
            KeyError: window 无法解析到任何已知通道.
        """
        chosen = window if window is not None else self._default_window

        # 复合编码 (session:url|prefix:conv_id): 直接透传
        if chosen.startswith("session:"):
            return chosen

        # 已编码的会话类型前缀 (来自 reply_to): 直接透传
        if chosen.startswith("cid:") or chosen.startswith("p2p:"):
            return chosen

        # legacy oc_ 前缀 (私聊): 直接透传
        if chosen.startswith("oc_"):
            return chosen

        # 群名 → webhook 通道 (需要同时在 windows 和 webhooks 中)
        if chosen in self._windows:
            if chosen not in self._webhooks:
                msg = f"bot={self.name} 未知 window={chosen!r} (无 webhook)"
                raise KeyError(msg)
            return chosen

        # 反向查找: chosen 是配置的 conversationId, 映射回群名
        for group_name, conv_id in self._windows.items():
            if conv_id == chosen:
                if group_name not in self._webhooks:
                    msg = f"bot={self.name} 未知 window={group_name!r} (无 webhook)"
                    raise KeyError(msg)
                return group_name

        msg = f"bot={self.name} 未知 window={chosen!r}"
        raise KeyError(msg)

    @staticmethod
    def _parse_window(
        resolved: str,
    ) -> tuple[str, str, str | None, str | None]:
        """从已解析的 window 提取发送通道和会话 ID.

        支持复合编码 ``session:url|cid:conv_id`` (或 ``p2p:``), 其中:
        - primary = session 通道 (sessionWebhook URL)
        - fallback = SDK 通道 (org_group / private)

        Returns:
            (channel, conv_id, fb_channel, fb_conv_id):
            - ``("session", url, fb_ch, fb_id)``: sessionWebhook 优先, fb 为后备
            - ``("org_group", conv_id, None, None)``: 群聊 SDK 通道
            - ``("private", conv_id, None, None)``: 私聊 SDK 通道
            - ``("webhook", group_name, None, None)``: 群聊 webhook 通道
        """
        # 复合编码: session:url|prefix:conv_id
        if resolved.startswith("session:"):
            parts = resolved.split("|", 1)
            url = parts[0][8:]
            fb_ch, fb_id = None, None
            if len(parts) > 1:
                fb = parts[1]
                if fb.startswith("cid:"):
                    fb_ch, fb_id = "org_group", fb[4:]
                elif fb.startswith("p2p:"):
                    fb_ch, fb_id = "private", fb[4:]
            return ("session", url, fb_ch, fb_id)

        if resolved.startswith("cid:"):
            return ("org_group", resolved[4:], None, None)
        if resolved.startswith("p2p:"):
            return ("private", resolved[4:], None, None)
        if resolved.startswith("oc_"):
            return ("private", resolved, None, None)
        return ("webhook", resolved, None, None)

    def set_dingtalk_stream_client(self, client: Any) -> None:
        """注入 DingtalkStreamClient 引用，用于 CardReplier 发送卡片.

        Args:
            client: DingTalkStreamClient 实例.
        """
        self._dingtalk_stream_client = client
        logger.debug("bot=%s 注入 DingtalkStreamClient", self.name)

    async def stop(self) -> None:
        """关闭底层 HTTP Session..

        PR-18:_session = requests.Session() 在 __init__ 创建,若 App.stop 不显式关闭,
        进程退出前会一直挂着,造成资源泄漏 + 连接不释放.
        """
        try:
            self._session.close()
        except Exception as exc:
            logger.debug("bot=%s session close 异常 | %s", self.name, exc)

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        window: str | None = None,
    ) -> bool:
        """发送文本消息.

        Args:
            content: 消息内容.
            at: 需要 @ 的用户手机号列表.
            is_at_all: 是否 @ 所有人.
            window: 目标会话窗口.

        Returns:
            bool: 发送是否成功.
        """
        return await asyncio.to_thread(
            self._send_text_sync,
            content,
            at,
            is_at_all,
            window,
        )

    def _send_text_sync(
        self,
        content: str,
        at: list[str] | None,
        is_at_all: bool,
        window: str | None,
    ) -> bool:
        """同步发送文本消息.

        四通道路由 (按优先级):
        - ``session:`` → sessionWebhook (HTTP POST, 最可靠的回复方式)
        - ``cid:`` → OrgGroupSendRequest (群聊 SDK)
        - ``p2p:`` / ``oc_`` → PrivateChatSendRequest (私聊 SDK)
        - 群名 → webhook (群聊 webhook)

        Args:
            content: 消息内容.
            at: @ 列表.
            is_at_all: 是否 @ 所有人.
            window: 目标窗口.

        Returns:
            bool: 发送是否成功.
        """
        req_id = current_trace_id()
        if not self._webhooks and not self._windows:
            logger.error("[%s] bot=%s 无 webhook 通道且无 SDK 通道,无法发送消息", req_id, self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False

        if len(content) > _MAX_CONTENT_LENGTH:
            content = content[:_MAX_CONTENT_LENGTH]

        channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)

        # sessionWebhook 通道 (优先, 群聊/私聊通用)
        if channel == "session":
            body: dict[str, Any] = {"msgtype": "text", "text": {"content": content}}
            if is_at_all:
                body["at"] = {"isAtAll": True}
            elif at:
                body["at"] = {"atMobiles": list(at)}
            try:
                resp = self._session.post(conv_id, json=body, timeout=10)
                resp.raise_for_status()
                return True
            except Exception as exc:
                logger.warning(
                    "[%s] sessionWebhook 发送失败, 尝试 fallback | bot=%s | %s: %s",
                    req_id,
                    self.name,
                    type(exc).__name__,
                    exc,
                )
                # 降级到 fallback 通道
                if fb_ch == "org_group" and fb_id:
                    return self._org_group_send(
                        fb_id, "sampleText", json.dumps({"content": content}),
                    )
                if fb_ch == "private" and fb_id:
                    if not self._private_chat_enabled:
                        return False
                    return self._private_chat_send(
                        fb_id, "sampleText", json.dumps({"content": content}),
                    )
                return False

        # 私聊 SDK 通道
        if channel == "private":
            if not self._private_chat_enabled:
                logger.warning(
                    "bot=%s 私聊功能未启用，忽略私聊消息发送 | window=%s",
                    self.name,
                    resolved,
                )
                return False
            return self._private_chat_send(
                conv_id,
                "sampleText",
                json.dumps({"content": content}),
            )

        # 群聊 SDK 通道 (cid: 前缀, conversationId 不在配置中, 走 OrgGroupSend)
        if channel == "org_group":
            return self._org_group_send(
                conv_id,
                "sampleText",
                json.dumps({"content": content}),
            )

        # webhook 通道 (群名)
        webhook = self._webhooks[conv_id]
        body = {"msgtype": "text", "text": {"content": content}}
        if is_at_all:
            body["at"] = {"isAtAll": True}
        elif at:
            body["at"] = {"atMobiles": list(at)}

        try:
            resp = self._session.post(webhook, json=body, timeout=10)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning(
                "[%s] webhook 发送失败 | bot=%s window=%s | %s: %s",
                req_id,
                self.name,
                resolved,
                type(exc).__name__,
                exc,
            )
            return False
        return True

    async def send_ding(
        self,
        receivers: list[str],
        content: str,
        *,
        remind_type: int = 1,
        call_voice: bool = False,
    ) -> str | None:
        """发送 Ding 强提醒.

        Args:
            receivers: 用户 staff_id 列表.
            content: 提醒内容.
            remind_type: 提醒类型 (1=管理员指定, 2=所有人).
            call_voice: 是否语音提醒.

        Returns:
            str | None: ding_id 或 None.
        """
        # Ding 频率限制
        import time
        current_time = time.time()
        window_duration = 60.0  # 1 分钟窗口

        # 重置窗口计数
        if current_time - self._ding_window_start >= window_duration:
            self._ding_sent_count = 0
            self._ding_window_start = current_time

        # 检查是否超限
        if self._ding_sent_count >= self._ding_rate_limit:
            logger.warning(
                "Ding 发送频率超限 | bot=%s | limit=%d | "
                "sent=%d | 等待 %d 秒",
                self.name,
                self._ding_rate_limit,
                self._ding_sent_count,
                int(window_duration - (current_time - self._ding_window_start)),
            )
            return None

        try:
            headers = RobotSendDingHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token

            req = RobotSendDingRequest(
                receiver_user_id_list=receivers,
                content=content,
                remind_type=remind_type,
                call_voice=call_voice,
                robot_code=self._robot_code,
            )

            resp = self._robot_client.robot_send_ding_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )

            if resp.body and resp.body.ding_send_result_id:
                self._ding_sent_count += 1
                return resp.body.ding_send_result_id
            return None
        except Exception as exc:
            logger.warning(
                "send_ding 失败 | bot=%s | receivers=%s | %s: %s",
                self.name,
                receivers,
                type(exc).__name__,
                exc,
            )
            return None

    async def send_card(
        self,
        template_id: str,
        card_data: dict[str, Any],
        *,
        callback_type: str = "STREAM",
        callback_route_key: str = "",
        at_sender: bool = False,
        at_all: bool = False,
        support_forward: bool = True,
        window: str | None = None,
    ) -> str | None:
        """发送交互卡片.

        优先使用 card_1_0 SDK 直接发送。如果 SDK 调用失败，降级为普通文本消息。

        如果传入的 template_id 是已注册的模板名称，会自动查找对应的模板 ID。

        Args:
            template_id: 卡片模板 ID 或已注册的模板名称.
            card_data: 卡片数据.
            callback_type: 回调类型 ("STREAM" | "HTTP").
            callback_route_key: 回调路由 key.
            at_sender: 是否 @ 发件人（仅群聊有效）.
            at_all: 是否 @ 所有人（仅群聊有效）.
            support_forward: 是否支持转发.
            window: 目标窗口.

        Returns:
            str | None: card_instance_id 或 None (降级时返回 None).
        """
        # 支持模板名称查找
        if template_id in self._card_templates:
            template_id = self._card_templates[template_id]
            logger.debug("bot=%s 使用模板名称对应的 ID | template_id=%s", self.name, template_id)

        resolved = self._resolve_window(window) if window else self._default_window

        # 判断会话类型: session 通道降级到 fallback; p2p:/oc_ 是私聊, 其余按群聊
        channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)
        if channel == "session":
            # 卡片不支持 sessionWebhook, 降级到 fallback
            conv_id = fb_id or conv_id
            channel = fb_ch or channel
        is_private = channel == "private"

        # 尝试使用 card_1_0 SDK 发送
        try:
            card_instance_id = await self._send_card_via_sdk(
                template_id=template_id,
                card_data=card_data,
                conversation_id=conv_id,
                is_private=is_private,
                callback_type=callback_type,
                callback_route_key=callback_route_key,
                at_sender=at_sender,
                at_all=at_all,
                support_forward=support_forward,
            )
            if card_instance_id:
                logger.info(
                    "send_card 成功 | bot=%s | window=%s | template=%s | card_instance_id=%s",
                    self.name,
                    resolved,
                    template_id,
                    card_instance_id,
                )
                return card_instance_id
        except Exception as exc:
            logger.warning(
                "send_card SDK 失败，降级为文本 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )

        # 降级为普通文本消息
        fallback_content = card_data.get("title", "您有一个新卡片消息")
        fallback_text = card_data.get("content", "")
        content = f"{fallback_content}\n{fallback_text}" if fallback_text else fallback_content
        logger.info(
            "send_card 降级为文本消息 | bot=%s | window=%s | template=%s",
            self.name,
            resolved,
            template_id,
        )
        success = await self.send_text(content, window=resolved)
        return template_id if success else None

    async def _send_card_via_sdk(
        self,
        template_id: str,
        card_data: dict[str, Any],
        conversation_id: str,
        is_private: bool,
        callback_type: str,
        callback_route_key: str,
        at_sender: bool,
        at_all: bool,
        support_forward: bool,
    ) -> str | None:
        """通过 card_1_0 SDK 发送卡片.

        Args:
            template_id: 卡片模板 ID.
            card_data: 卡片数据.
            conversation_id: 会话 ID.
            is_private: 是否私聊.
            callback_type: 回调类型.
            callback_route_key: 回调路由 key.
            at_sender: 是否 @ 发件人.
            at_all: 是否 @ 所有人.
            support_forward: 是否支持转发.

        Returns:
            str | None: card_instance_id 或 None.
        """
        # 懒加载 card_1_0 SDK 客户端
        if self._card_client is None:
            self._card_client = card_client.Client(self._token._sdk_config)

        # 构建请求
        request = card_models.CreateAndDeliverRequest(
            card_template_id=template_id,
            card_data=card_models.CreateAndDeliverRequestCardData(
                card_param_map=card_data,
            ),
            callback_type=callback_type,
        )

        if callback_type == "HTTP" and callback_route_key:
            request.callback_route_key = callback_route_key

        # 构建 space_id 和 deliver_model
        if is_private:
            # 私聊：使用 IM_ROBOT space
            request.open_space_id = f"dtv1.card//IM_ROBOT.{conversation_id}"
            request.im_single_open_deliver_model = (
                card_models.CreateAndDeliverRequestImSingleOpenDeliverModel()
            )
            logger.debug(
                "bot=%s 私聊卡片 | space_id=%s",
                self.name,
                request.open_space_id,
            )
        else:
            # 群聊：使用 IM_GROUP space
            request.open_space_id = f"dtv1.card//IM_GROUP.{conversation_id}"
            group_deliver = card_models.CreateAndDeliverRequestImGroupOpenDeliverModel(
                robot_code=self._robot_code,
            )

            # @ 设置
            if at_all:
                group_deliver.at_user_ids = {"@ALL": "@ALL"}
            elif at_sender:
                # 群聊 @发件人需要 sender_staff_id，这里简化处理
                pass

            request.im_group_open_deliver_model = group_deliver
            logger.debug(
                "bot=%s 群聊卡片 | space_id=%s",
                self.name,
                request.open_space_id,
            )

        # 同步调用 SDK（card_1_0 SDK 客户端没有 async 方法）
        def _call() -> str | None:
            resp = self._card_client.create_and_deliver(request)
            if resp.body and resp.body.result:
                return resp.body.result.card_instance_id
            return None

        return await asyncio.to_thread(_call)

    async def send_image(self, path_or_url: str, *, window: str | None = None) -> bool:
        """发送图片消息.

        Args:
            path_or_url: 图片路径或 URL.
            window: 目标会话窗口.

        Returns:
            bool: 发送是否成功.
        """
        return await asyncio.to_thread(self._send_image_sync, path_or_url, window)

    def _send_image_sync(self, path_or_url: str, window: str | None) -> bool:
        """同步发送图片消息.

        通道优先级: session → 降级 fallback → org_group/private/webhook.
        sessionWebhook 不支持 SDK msg_key, 需降级到 fallback SDK 通道.

        Args:
            path_or_url: 图片路径或 URL.
            window: 目标窗口.

        Returns:
            bool: 发送是否成功.
        """
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False

        channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)

        # session 通道: 降级到 fallback (sessionWebhook 不支持 sampleImageMsg)
        if channel == "session":
            if fb_ch == "private" and fb_id:
                if not self._private_chat_enabled:
                    return False
                return self._send_image_to_private(path_or_url, fb_id)
            # org_group 或 webhook: 用 fb_id 作为 open_conv_id
            if fb_ch == "org_group" and fb_id:
                conv_id = fb_id
                channel = "org_group"
            else:
                logger.warning("bot=%s session 通道无 fallback, 无法发图片", self.name)
                return False

        # 私聊 SDK 通道
        if channel == "private":
            if not self._private_chat_enabled:
                logger.warning(
                    "bot=%s 私聊功能未启用，忽略私聊消息发送 | window=%s",
                    self.name,
                    resolved,
                )
                return False
            return self._send_image_to_private(path_or_url, conv_id)

        # 群聊 SDK 通道: cid: 前缀直接用 conversationId, 群名需查 windows
        if channel == "org_group":
            open_conv_id = conv_id
        else:  # webhook (群名)
            if conv_id not in self._windows:
                logger.error("bot=%s 无 SDK 通道,无法发图片到群 %r", self.name, conv_id)
                return False
            open_conv_id = self._windows[conv_id]

        # P0-12 fix: URL scheme 优先, 本地路径必须存在且 is_absolute.
        is_url = bool(path_or_url) and (
            path_or_url.startswith(("http://", "https://", "oss://", "s3://", "ftp://"))
        )
        if is_url:
            photo_url = path_or_url
        else:
            p_obj = pathlib.Path(path_or_url)
            if not p_obj.is_absolute():
                logger.warning(
                    "bot=%s 图片路径必须是绝对路径或 http(s) URL, 收到: %s",
                    self.name,
                    path_or_url,
                )
                return False
            if not p_obj.exists():
                logger.warning("bot=%s 图片文件不存在: %s", self.name, path_or_url)
                return False
            media_id = self._upload_file(path_or_url, _file_kind(path_or_url))
            if not media_id:
                return False
            photo_url = media_id

        return self._org_group_send(open_conv_id, "sampleImageMsg", json.dumps({"photoURL": photo_url}))

    def _send_image_to_private(self, path_or_url: str, open_conversation_id: str) -> bool:
        """发送图片到私聊会话.

        Args:
            path_or_url: 图片路径或 URL.
            open_conversation_id: 私聊会话 ID.

        Returns:
            bool: 发送是否成功.
        """
        is_url = bool(path_or_url) and (
            path_or_url.startswith(("http://", "https://", "oss://", "s3://", "ftp://"))
        )
        if is_url:
            photo_url = path_or_url
        else:
            p_obj = pathlib.Path(path_or_url)
            if not p_obj.is_absolute():
                logger.warning(
                    "bot=%s 图片路径必须是绝对路径或 http(s) URL, 收到: %s",
                    self.name,
                    path_or_url,
                )
                return False
            if not p_obj.exists():
                logger.warning("bot=%s 图片文件不存在: %s", self.name, path_or_url)
                return False
            media_id = self._upload_file(path_or_url, _file_kind(path_or_url))
            if not media_id:
                return False
            photo_url = media_id

        msg_param = json.dumps({"photoURL": photo_url})
        return self._private_chat_send(open_conversation_id, "sampleImageMsg", msg_param)

    async def send_file(self, path: str, *, window: str | None = None) -> bool:
        """发送文件消息.

        Args:
            path: 文件路径(必须是绝对路径).
            window: 目标会话窗口.

        Returns:
            bool: 发送是否成功.
        """
        return await asyncio.to_thread(self._send_file_sync, path, window)

    def _send_file_sync(self, path: str, window: str | None) -> bool:
        """同步发送文件消息.

        通道优先级: session → 降级 fallback → org_group/private/webhook.
        sessionWebhook 不支持 SDK msg_key, 需降级到 fallback SDK 通道.

        Args:
            path: 文件路径(必须是绝对路径).
            window: 目标窗口.

        Returns:
            bool: 发送是否成功.

        Raises:
            ValueError: 如果文件路径不是绝对路径.
        """
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False

        channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)

        # session 通道: 降级到 fallback (sessionWebhook 不支持 sampleFile)
        if channel == "session":
            if fb_ch == "private" and fb_id:
                if not self._private_chat_enabled:
                    return False
                return self._send_file_to_private(path, fb_id)
            if fb_ch == "org_group" and fb_id:
                conv_id = fb_id
                channel = "org_group"
            else:
                logger.warning("bot=%s session 通道无 fallback, 无法发文件", self.name)
                return False

        # 私聊 SDK 通道
        if channel == "private":
            if not self._private_chat_enabled:
                logger.warning(
                    "bot=%s 私聊功能未启用，忽略私聊消息发送 | window=%s",
                    self.name,
                    resolved,
                )
                return False
            return self._send_file_to_private(path, conv_id)

        # 群聊 SDK 通道: cid: 前缀直接用 conversationId, 群名需查 windows
        if channel == "org_group":
            open_conv_id = conv_id
        else:  # webhook (群名)
            if conv_id not in self._windows:
                logger.error("bot=%s 无 SDK 通道,无法发文件到群 %r", self.name, conv_id)
                return False
            open_conv_id = self._windows[conv_id]

        if not pathlib.Path(path).is_absolute():
            msg = f"file 类型必须是本地路径: {path}"
            raise ValueError(msg)
        media_id = self._upload_file(path, _file_kind(path))
        if not media_id:
            return False

        msg_param = json.dumps({
            "mediaId": media_id,
            "fileName": pathlib.Path(path).name,
            "fileType": pathlib.Path(path).suffix.lstrip(".") or "file",
        })
        return self._org_group_send(open_conv_id, "sampleFile", msg_param)

    def _send_file_to_private(self, path: str, open_conversation_id: str) -> bool:
        """发送文件到私聊会话.

        Args:
            path: 文件路径(必须是绝对路径).
            open_conversation_id: 私聊会话 ID.

        Returns:
            bool: 发送是否成功.

        Raises:
            ValueError: 如果文件路径不是绝对路径.
        """
        if not pathlib.Path(path).is_absolute():
            msg = f"file 类型必须是本地路径: {path}"
            raise ValueError(msg)
        media_id = self._upload_file(path, _file_kind(path))
        if not media_id:
            return False

        msg_param = json.dumps({
            "mediaId": media_id,
            "fileName": pathlib.Path(path).name,
            "fileType": pathlib.Path(path).suffix.lstrip(".") or "file",
        })
        return self._private_chat_send(open_conversation_id, "sampleFile", msg_param)

    # -- 内部 ---------------------------------------------------------------

    def _upload_file(self, path: str, kind: str) -> str | None:
        """上传文件到钉钉媒体接口.

        Args:
            path: 文件路径.
            kind: 文件类型(image/voice/video/file).

        Returns:
            str: 媒体 ID, 失败返回 None.
        """
        url = "https://oapi.dingtalk.com/media/upload"
        body = {"type": kind}
        try:
            params = {"access_token": self._token.access_token}
            with pathlib.Path(path).open("rb") as f:
                files = {"media": f}
                resp = self._session.post(url, data=body, files=files, params=params, timeout=30)
            resp.raise_for_status()
        except FileNotFoundError:
            logger.error("upload_file 文件不存在 | path=%s", path)
            return None
        except (OSError, requests.RequestException, ValueError) as exc:
            logger.warning("upload_file 失败 | %s: %s", type(exc).__name__, exc)
            return None
        try:
            return resp.json().get("media_id")
        except Exception:
            logger.warning("upload_file 响应解析失败 | path=%s", path)
            return None

    def _private_chat_send(self, open_conversation_id: str, msg_key: str, msg_param: str) -> bool:
        """私聊发送（通过 SDK）.

        支持 msg_key:
        - sampleText: {"content": "..."}
        - sampleImageMsg: {"photoURL": "..."}  (media_id 或 URL)
        - sampleFile: {"mediaId": "...", "fileName": "...", "fileType": "..."}

        Args:
            open_conversation_id: 私聊会话 ID (oc_xxx 格式).
            msg_key: 消息类型.
            msg_param: JSON 格式的消息参数.

        Returns:
            bool: 发送是否成功.
        """
        try:
            headers = PrivateChatSendHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = PrivateChatSendRequest(
                msg_param=msg_param,
                msg_key=msg_key,
                open_conversation_id=open_conversation_id,
                robot_code=self._robot_code,
            )
            self._robot_client.private_chat_send_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "private_chat_send 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False

    def _org_group_send(self, open_id: str, msg_key: str, msg_param: str) -> bool:
        try:
            headers = OrgGroupSendHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = OrgGroupSendRequest(
                msg_param=msg_param,
                msg_key=msg_key,
                open_conversation_id=open_id,
                robot_code=self._robot_code,
            )
            self._robot_client.org_group_send_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )
        except Exception as exc:  # SDK 边界:吞掉非预期失败转布尔
            logger.warning(
                "org_group_send 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False
        return True

    async def query_read_status(
        self,
        process_query_key: str,
        *,
        window: str | None = None,
    ) -> ReadStatusResult | None:
        """查询消息已读状态.

        Args:
            process_query_key: 发送消息时返回的 process_query_key.
            window: 目标窗口.

        Returns:
            ReadStatusResult | None: 查询结果.
        """
        try:
            resolved = self._resolve_window(window) if window else self._default_window
            channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)

            # session 通道降级到 fallback (已读查询不支持 sessionWebhook)
            if channel == "session":
                conv_id = fb_id or conv_id
                channel = fb_ch or channel

            # 已读状态查询仅支持群聊; webhook 通道(群名)需查 windows 获取 conversationId
            if channel == "org_group":
                open_conv_id = conv_id
            elif channel == "webhook":
                if conv_id not in self._windows:
                    logger.warning("bot=%s 无法查询已读状态: 群 %r 无 conversationId", self.name, conv_id)
                    return None
                open_conv_id = self._windows[conv_id]
            else:
                logger.warning("bot=%s 私聊不支持已读状态查询", self.name)
                return None

            headers = OrgGroupQueryHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token

            req = OrgGroupQueryRequest(
                process_query_key=process_query_key,
                open_conversation_id=open_conv_id,
                robot_code=self._robot_code,
            )

            resp = self._robot_client.org_group_query_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )

            if resp.body:
                read_list = resp.body.read_user_ids or []
                return ReadStatusResult(
                    send_status=resp.body.send_status or "UNKNOWN",
                    read_count=len(read_list),
                    unread_count=0,  # 需要计算
                    read_user_ids=[u.user_id for u in read_list if hasattr(u, "user_id")],
                )
            return None
        except Exception as exc:
            logger.warning(
                "query_read_status 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return None


BotInstance = _BotInstance


__all__ = ["BotInstance"]
