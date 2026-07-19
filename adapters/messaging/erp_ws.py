"""ERP WS Peer - 主动连接外部 ERP 发送消息。

PR-3:从 platform.runtime.peer 搬出。ErpInstance 实现 core.ports.MessageChannel Protocol。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)
__message_channel__: bool = True


class ErpInstance:
    """Erp peer:用 ws client 发,收消息由 ErpClientSource 负责。"""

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
        """连接 ERP ws。

        警告:此方法仅用于单元测试 + 手工调试,生产代码不应调用。

        生产路径里,``ErpClientSource``(主动连)直接用 ``websockets.connect``
        自管理 ws 连接,绕开本实例;``ErpServerSource``(被动接)走 FastAPI 路由,
        也不会调用本方法。

        ErpInstance 作为 Peer 注册到 App.peers 后,需要外部显式调用 connect()
        并把 ws 句柄注入 _ws,否则 send_text 会因 _ws is None 返回 False。
        这就是为什么 config_loader 注册 erp peer 时不需要 .connect()
        ——ERP 双向收发由对应的 ErpSource 接管。
        """
        import websockets
        self._ws = await websockets.connect(self._ws_url)

    async def send_text(self, content: str, *,
                        at: list[str] | None = None,
                        is_at_all: bool = False,
                        message_type: str | None = None) -> bool:
        if self._ws is None:
            logger.warning("erp=%s 未连接", self.name)
            return False
        msg_type = message_type if message_type else self._default_message_type
        payload = {"content": content, "from": self.name, "message_type": msg_type}
        async with self._send_lock:
            try:
                await self._ws.send(json.dumps({
                    "type": msg_type,
                    "payload": payload,
                    "source": "app",
                }))
                return True
            except Exception as exc:
                logger.warning(
                    "erp 发送失败 | peer=%s | %s: %s",
                    self.name, type(exc).__name__, exc,
                )
                return False

    async def send_image(self, path_or_url: str, *,
                         message_type: str | None = None) -> bool:
        return await self.send_text(f"[image] {path_or_url}", message_type=message_type)

    async def send_file(self, path: str, *, message_type: str | None = None) -> bool:
        return await self.send_text(f"[file] {path}", message_type=message_type)

    async def stop(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None


__all__ = ["ErpInstance"]
