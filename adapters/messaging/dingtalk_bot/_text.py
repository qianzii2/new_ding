# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_text.py - Text/Image/File Capability Mixin.

B.4 重构: Capability Mixin 拆分.

.. note::
    ``_send_text_sync`` / ``_send_image_sync`` / ``_send_file_sync`` 三个方法
    共享通道路由逻辑 (``_resolve_window`` → ``_parse_window`` → channel switch),
    但各自 msg_key 和 body 构造不同. 曾考虑提取公共 ``_route_and_send`` 方法,
    但三个方法的差异点 (sessionWebhook 是否支持该 msg_key, 降级路径不同,
    URL vs 本地路径处理不同) 会使公共方法参数膨胀, 反而降低可读性.
    因此保留显式重复, 不做抽象合并.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from adapters.messaging.dingtalk_bot._base import _file_kind
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _TextCapabilityMixin:
    """send_text / send_image / send_file / query_read_status 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _session: Any
    _token: Any
    _windows: dict[str, str]
    _webhooks: dict[str, str]
    _private_chat_enabled: bool
    _default_window: str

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
        from corepkg.runtime.trace import current_trace_id

        req_id = current_trace_id()
        if not self._webhooks and not self._windows:
            logger.error("[%s] bot=%s 无 webhook 通道且无 SDK 通道,无法发送消息", req_id, self.name)
            return False
        try:
            resolved = self._resolve_window(window)
        except KeyError:
            logger.warning("bot=%s 无法解析 window=%r", self.name, window)
            return False

        if len(content) > 2048:
            original_len = len(content)
            content = content[:2048]
            logger.warning("bot=%s send_text 内容被截断 | 原始长度=%d | 截断到2048", self.name, original_len)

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
        import pathlib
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
        """发送图片到私聊会话."""
        import pathlib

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
        import pathlib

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
        """发送文件到私聊会话."""
        import pathlib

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


__all__ = ["_TextCapabilityMixin"]
