# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ERP WS Peer - 主动连接外部 ERP 发送消息.

B.5 重构 + PR #1 stub 修复:
- ErpInstance 只实现 CoreChannel (send_text/send_image/send_file/stop).
- 其余 23 个钉钉特有方法已删除 (原 stub 返回 False/None 会被
  has_capability(ErpInstance, XxxCapability) 误判为支持).
- has_capability() 使用 hasattr + callable 判断, 删除后正确返回 False.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import websockets

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _ErpInstance:
    """Erp peer: 用 ws client 发, 收消息由 ErpClientSource 负责.

    B.5 重构后: 仅实现 CoreChannel 方法.
    其他 Capability 一律通过 has_capability() 检查, 不再需要 stub.
    """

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
        """连接 ERP ws..

        警告: 此方法仅用于单元测试 + 手工调试,生产代码不应调用.

        生产路径里, ``ErpClientSource``(主动连)直接用 ``websockets.connect``
        自管理 ws 连接,绕开本实例; ``ErpServerSource``(被动接)走 FastAPI 路由,
        也不会调用本方法.
        """
        try:
            self._ws = await websockets.connect(self._ws_url)
        except Exception as exc:
            logger.warning("erp=%s 连接失败 | %s: %s", self.name, type(exc).__name__, exc)
            raise

    # ============================================================
    # CoreChannel 实现
    # ============================================================

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        message_type: str | None = None,
    ) -> bool:
        """发送文本消息.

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
        payload = {"content": content, "sender": self.name, "message_type": msg_type}
        async with self._send_lock:
            try:
                data = json.dumps({
                    "type": msg_type,
                    "payload": payload,
                    "source": "app",
                })
                send = getattr(self._ws, "send", None) or self._ws.do_send
                await send(data)
            except Exception as exc:
                logger.warning(
                    "erp 发送失败 | peer=%s | %s: %s",
                    self.name,
                    type(exc).__name__,
                    exc,
                )
                return False
            return True

    async def send_image(self, path_or_url: str, *, message_type: str | None = None) -> bool:
        """发送图片.

        P0-11 fix: 显式抛 NotImplementedError, 让调用方立刻发现 ERP 通道暂未实现图片上传.

        Raises:
            NotImplementedError: 始终.

        Returns:
            bool: 永不返回 (raise 终止). 类型注解保留为 bool 以满足 Protocol.
        """
        msg = (
            "ErpWsInstance.send_image 未实现: ERP WebSocket 协议不支持二进制"
            "图片上传. 请改用 send_text 描述图片, 或在协议层扩展."
        )
        raise NotImplementedError(msg)

    async def send_file(self, path: str, *, message_type: str | None = None) -> bool:
        """发送文件.

        P0-11 fix: 显式抛 NotImplementedError.

        Raises:
            NotImplementedError: 始终.

        Returns:
            bool: 永不返回 (raise 终止). 类型注解保留以满足 Protocol.
        """
        msg = (
            "ErpWsInstance.send_file 未实现: ERP WebSocket 协议不支持二进制"
            "文件上传. 请改用 send_text 描述文件, 或在协议层扩展."
        )
        raise NotImplementedError(msg)

    async def stop(self) -> None:
        """停止并关闭 WebSocket 连接."""
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception as exc:
                logger.debug("erp=%s 关闭连接异常 | %s: %s", self.name, type(exc).__name__, exc)
            self._ws = None


ErpInstance = _ErpInstance


__all__ = ["ErpInstance"]
