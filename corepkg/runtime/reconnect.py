"""ReconnectFSM - WebSocket / 长连接重连状态机。

PR-9b 引入:
- 4 个状态:CONNECTING → CONNECTED → BACKOFF → CONNECTING | STOPPED
- 指数退避 + jitter,默认 base=3s, max=60s, jitter=30%
- run(connect_fn, on_connected) 自动循环,直到 stop()
- set_anyio(True) 后 sleep 用 anyio.sleep(在 taskgroup 内可被 cancel)
"""

from __future__ import annotations

import asyncio
import random
from typing import Any, Awaitable, Callable

from .logging import get_logger

logger = get_logger(__name__)


ConnectFn = Callable[[], Awaitable[Any]]
OnConnectedFn = Callable[[Any], Awaitable[None]]


class ReconnectFSM:
    """CONNECTING → CONNECTED → BACKOFF → CONNECTING | STOPPED"""

    STATE_CONNECTING = "connecting"
    STATE_CONNECTED = "connected"
    STATE_BACKOFF = "backoff"
    STATE_STOPPED = "stopped"

    def __init__(
        self,
        *,
        base_delay: float = 3.0,
        max_delay: float = 60.0,
        jitter: float = 0.3,
    ) -> None:
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.jitter = jitter
        self.state = self.STATE_CONNECTING
        self._stopped = False
        self._use_anyio = False
        self._current_delay = base_delay

    def set_anyio(self, flag: bool) -> None:
        self._use_anyio = flag

    def stop(self) -> None:
        self._stopped = True

    async def run(
        self,
        connect_fn: ConnectFn,
        on_connected: OnConnectedFn,
    ) -> None:
        delay = self.base_delay
        while not self._stopped:
            self.state = self.STATE_CONNECTING
            try:
                ws = await connect_fn()
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ReconnectFSM connect 失败 | %s: %s",
                    type(exc).__name__, exc,
                )
                await self._sleep_backoff(delay)
                delay = min(delay * 2, self.max_delay)
                self._current_delay = delay
                continue

            self.state = self.STATE_CONNECTED
            delay = self.base_delay
            self._current_delay = delay
            try:
                await on_connected(ws)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ReconnectFSM on_connected 异常 | %s: %s",
                    type(exc).__name__, exc,
                )
                await self._sleep_backoff(delay)
                delay = min(delay * 2, self.max_delay)
                self._current_delay = delay

        self.state = self.STATE_STOPPED

    async def _sleep_backoff(self, base: float) -> None:
        if self._stopped:
            return
        self.state = self.STATE_BACKOFF
        jitter = base * self.jitter
        sleep_for = base + random.uniform(-jitter, jitter)
        if self._use_anyio:
            import anyio
            await anyio.sleep(sleep_for)
        else:
            await asyncio.sleep(sleep_for)


__all__ = ["ReconnectFSM"]
