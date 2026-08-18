# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_base.py - BotInstance 骨架: __init__ + 共享字段 + 内部工具方法.

B.4 重构: 钉钉 Bot 拆包, _BotInstance 移到此文件作为骨架,
9 个 Capability Mixin 在独立文件中定义, BotInstance 通过多继承组合.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
from typing import Any

import requests
from alibabacloud_dingtalk.robot_1_0.client import Client as RobotClient
from alibabacloud_dingtalk.robot_1_0.models import (
    OrgGroupRecallHeaders,
    OrgGroupRecallRequest,
    OrgGroupSendHeaders,
    OrgGroupSendRequest,
    PrivateChatSendHeaders,
    PrivateChatSendRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger
from corepkg.runtime.peer import BotInstanceRegistry

logger = get_logger(__name__)
# E402: SDK 边界——dingtalk_token 导入放在 logger 之后，确保 token 初始化失败时能记录日志
from adapters.messaging.dingtalk_token import DingtalkToken   # ruff: ignore[module-import-not-at-top-of-file]

# 全局 BotInstance 注册表，用于 DingtalkStreamSource 注入 DingtalkStreamClient
# （由 corepkg.runtime.peer.BotInstanceRegistry 单例提供）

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

    # 类属性声明仅用于类型检查器, 运行时由 __init__ 中 self.name = name 覆盖.
    # 默认值 "" 在 BotInstance 多继承路径中永远不会被使用 (__init__ 中 name 是必传参数),
    # 但若未来子类不调用 super().__init__ 则 name 会是空字符串.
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
        # === 深度集成新增配置 ===
        enable_recall: bool = True,
        enable_card_update: bool = True,
        enable_file_download: bool = True,
        download_dir: str = "./downloads",
    ) -> None:
        self.name = name
        self._robot_code = robot_code
        self._windows = conversation_windows
        self._webhooks = webhooks
        # 新增配置
        self._card_templates = card_templates or {}
        self._ding_rate_limit = ding_rate_limit
        self._private_chat_enabled = private_chat_enabled
        # 深度集成配置
        self._enable_recall = enable_recall
        self._enable_card_update = enable_card_update
        self._enable_file_download = enable_file_download
        self._download_dir = download_dir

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
        self._card_client: Any = None
        # DingtalkStream 客户端引用（用于 CardReplier 发送卡片）
        self._dingtalk_stream_client: Any = None
        # Ding 频率限制状态
        self._ding_sent_count: int = 0
        self._ding_window_start: float = 0.0

        # 注册到全局注册表（供 DingtalkStreamSource 查找并注入）
        BotInstanceRegistry.instance().register(self)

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

    async def send_text_and_get_key(
        self,
        content: str,
        *,
        window: str | None = None,
    ) -> str | None:
        """发送文本并返回 process_query_key (仅群聊 SDK 通道有效).

        用于已读状态查询: 先发消息拿 key, 再调 query_read_status.
        sessionWebhook/webhook/私聊不返回 key (协议限制), 返回 None.

        Args:
            content: 消息内容 (超长自动截断).
            window: 目标窗口.

        Returns:
            str | None: process_query_key.
        """
        text = content[:_MAX_CONTENT_LENGTH] if len(content) > _MAX_CONTENT_LENGTH else content
        return await asyncio.to_thread(self._send_text_for_key_sync, text, window)

    def _send_text_for_key_sync(self, content: str, window: str | None) -> str | None:
        """send_text_and_get_key 的同步实现."""
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("send_text_for_key 无法解析 window=%r | bot=%s", window, self.name)
            return None
        channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)
        open_id: str | None = None
        if channel == "org_group":
            open_id = conv_id
        elif channel == "session" and fb_ch == "org_group" and fb_id:
            open_id = fb_id
        elif channel == "webhook":
            open_id = self._windows.get(conv_id)
        if open_id is None:
            logger.warning(
                "send_text_for_key: 通道 %r 不支持已读查询 | bot=%s", channel, self.name,
            )
            return None
        return self._org_group_send_with_key(
            open_id, "sampleText", json.dumps({"content": content}),
        )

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
        """发送群聊消息 (兼容现有调用方, 返回 bool)."""
        return self._org_group_send_with_key(open_id, msg_key, msg_param) is not None

    def _org_group_send_with_key(
        self, open_id: str, msg_key: str, msg_param: str,
    ) -> str | None:
        """发送群聊消息并返回 process_query_key.

        Args:
            open_id: open_conversation_id.
            msg_key: 消息类型 (如 sampleText).
            msg_param: 消息体 JSON.

        Returns:
            str | None: process_query_key; 失败或无 key 时为 None.
        """
        try:
            headers = OrgGroupSendHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = OrgGroupSendRequest(
                msg_param=msg_param,
                msg_key=msg_key,
                open_conversation_id=open_id,
                robot_code=self._robot_code,
            )
            resp = self._robot_client.org_group_send_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            if resp.body and resp.body.process_query_key:
                return resp.body.process_query_key
            logger.warning(
                "org_group_send 成功但未返回 process_query_key | bot=%s", self.name,
            )
            return None
        except Exception as exc:
            logger.warning(
                "org_group_send 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None

    def _org_group_recall(self, message_id: str, open_id: str) -> bool:
        """撤回群聊消息.

        Args:
            message_id: 消息 ID (process_query_key).
            open_id: open_conversation_id.

        Returns:
            bool: 是否成功.
        """
        try:
            headers = OrgGroupRecallHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = OrgGroupRecallRequest(
                process_query_keys=[message_id],
                open_conversation_id=open_id,
                robot_code=self._robot_code,
            )
            self._robot_client.org_group_recall_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "_org_group_recall 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False

    def _private_chat_recall(self, message_id: str, open_conversation_id: str) -> bool:
        """撤回私聊消息.

        钉钉 SDK 没有单条私聊撤回接口，使用批量撤回 batch_recall_private_chat。

        Args:
            message_id: 消息 ID.
            open_conversation_id: 私聊会话 ID.

        Returns:
            bool: 是否成功.
        """
        try:
            from alibabacloud_dingtalk.robot_1_0.models import (
                BatchRecallPrivateChatHeaders,
                BatchRecallPrivateChatRequest,
            )
            headers = BatchRecallPrivateChatHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = BatchRecallPrivateChatRequest(
                open_conversation_id=open_conversation_id,
                process_query_keys=[message_id],
                robot_code=self._robot_code,
            )
            self._robot_client.batch_recall_private_chat_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "_private_chat_recall 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False


# Backward-compat: 顶层模块 import _BotInstance 时可从 _base 拿到.
# _MAX_CONTENT_LENGTH / _file_kind 是内部工具 (被 _text.py 显式 import),
# 不应出现在 __all__ 里, 收紧避免内部符号泄漏.
__all__ = ["_BotInstance"]
