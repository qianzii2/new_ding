# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ERP WS Peer - 主动连接外部 ERP 发送消息。.

PR-3:从 platform.runtime.peer 搬出。ErpInstance 实现 core.ports.MessageChannel Protocol。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any

import websockets

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)
__message_channel__: bool = True


class _ErpInstance:
    """Erp peer:用 ws client 发,收消息由 ErpClientSource 负责。."""

    name: str = ""

    def __init__(
        self,
        *,
        name: str,
        ws_url: str,
        default_message_type: str = "erp.reply",
    ) -> None:
        self.name = name
        self._ws_url = ws_url
        self._default_message_type = default_message_type
        self._ws: Any = None
        self._send_lock = asyncio.Lock()

    async def connect(self) -> None:
        """连接 ERP ws。.

        警告:此方法仅用于单元测试 + 手工调试,生产代码不应调用。

        生产路径里,``ErpClientSource``(主动连)直接用 ``websockets.connect``
        自管理 ws 连接,绕开本实例;``ErpServerSource``(被动接)走 FastAPI 路由,
        也不会调用本方法。

        ErpInstance 作为 Peer 注册到 App.peers 后,需要外部显式调用 connect()
        并把 ws 句柄注入 _ws,否则 send_text 会因 _ws is None 返回 False。
        这就是为什么 config_loader 注册 erp peer 时不需要 .connect()
        ——ERP 双向收发由对应的 ErpSource 接管。
        """
        self._ws = await websockets.connect(self._ws_url)

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,  # ruff:ignore[unused-method-argument] - reserved for interface compatibility
        is_at_all: bool = False,  # ruff:ignore[unused-method-argument] - reserved for interface compatibility
        message_type: str | None = None,
    ) -> bool:
        """发送文本消息。.

        Args:
            content: 消息内容.
            at: 未使用(保留接口兼容性).
            is_at_all: 未使用(保留接口兼容性).
            message_type: 消息类型.

        Returns:
            bool: 发送是否成功.
        """
        if self._ws is None:
            logger.warning("erp=%s 未连接", self.name)
            return False
        msg_type = message_type or self._default_message_type
        payload = {"content": content, "from": self.name, "message_type": msg_type}
        async with self._send_lock:
            try:
                data = json.dumps({
                    "type": msg_type,
                    "payload": payload,
                    "source": "app",
                })
                send = getattr(self._ws, "send", None) or self._ws.do_send
                await send(data)
            except Exception as exc:  # ruff:ignore[blind-except] - WS 边界:吞掉网络错误转布尔
                logger.warning(
                    "erp 发送失败 | peer=%s | %s: %s",
                    self.name,
                    type(exc).__name__,
                    exc,
                )
                return False
            return True

    async def send_image(self, path_or_url: str, *, message_type: str | None = None) -> bool:
        """发送图片(作为文本).

        Args:
            path_or_url: 图片路径或 URL.
            message_type: 消息类型.

        Returns:
            bool: 发送是否成功.
        """
        return await self.send_text(f"[image] {path_or_url}", message_type=message_type)

    async def send_file(self, path: str, *, message_type: str | None = None) -> bool:
        """发送文件(作为文本).

        Args:
            path: 文件路径.
            message_type: 消息类型.

        Returns:
            bool: 发送是否成功.
        """
        return await self.send_text(f"[file] {path}", message_type=message_type)

    async def stop(self) -> None:
        """停止并关闭 WebSocket 连接。."""
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
            self._ws = None


ErpInstance = _ErpInstance


__all__ = ["ErpInstance"]
