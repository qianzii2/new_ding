# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ReconnectFSM - WebSocket / 长连接重连状态机.

PR-9b 引入:
- 4 个状态: CONNECTING -> CONNECTED -> BACKOFF -> CONNECTING | STOPPED
- 指数退避 + jitter, 默认 base=3s, max=60s, jitter=30%
- run(connect_fn, on_connected) 自动循环, 直到 stop()
- set_anyio(True) 后 sleep 用 anyio.sleep (在 taskgroup 内可被 cancel)
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from secrets import SystemRandom
from typing import Any

import anyio

from .logging import get_logger

logger = get_logger(__name__)

# jitter 不需要密码学强度, 但 ruff 强制要求使用 secrets.SystemRandom 来避免 S311.
# 性能开销可忽略 (每秒最多调用 1 次).
_JITTER_RNG = SystemRandom()


ConnectFn = Callable[[], Awaitable[Any]]
OnConnectedFn = Callable[[Any], Awaitable[None]]


class _ReconnectFSM:
    """CONNECTING -> CONNECTED -> BACKOFF -> CONNECTING | STOPPED.

    Args:
        base_delay: 起始退避秒数.
        max_delay: 最大退避秒数.
        jitter: 抖动比例 (0~1).
    """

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

    def set_anyio(self, *, flag: bool) -> None:
        """切换 sleep 后端为 anyio (用于 taskgroup 内的可取消 sleep).

        Args:
            flag: True 使用 anyio.sleep, False 使用 asyncio.sleep.
        """
        self._use_anyio = flag

    def stop(self) -> None:
        """请求停止 FSM; run 循环将在下个边界退出."""
        self._stopped = True

    async def run(
        self,
        connect_fn: ConnectFn,
        on_connected: OnConnectedFn,
    ) -> None:
        """运行 FSM 主循环.

        Args:
            connect_fn: 建立连接的 async 函数.
            on_connected: 连接成功后的 async 回调.
        """
        delay = self.base_delay
        while not self._stopped:
            self.state = self.STATE_CONNECTING
            try:
                ws = await connect_fn()
            except (OSError, RuntimeError, TimeoutError) as exc:
                logger.warning(
                    "ReconnectFSM connect 失败 | %s: %s",
                    type(exc).__name__,
                    exc,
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
            except (OSError, RuntimeError, TimeoutError) as exc:
                logger.warning(
                    "ReconnectFSM on_connected 异常 | %s: %s",
                    type(exc).__name__,
                    exc,
                )
                await self._sleep_backoff(delay)
                delay = min(delay * 2, self.max_delay)
                self._current_delay = delay

        self.state = self.STATE_STOPPED

    async def _sleep_backoff(self, base: float) -> None:
        """根据 _use_anyio 切换 sleep 后端, 带 jitter.

        Args:
            base: 退避基准秒数.
        """
        if self._stopped:
            return
        self.state = self.STATE_BACKOFF
        jitter = base * self.jitter
        sleep_for = base + _JITTER_RNG.uniform(-jitter, jitter)
        if self._use_anyio:
            await anyio.sleep(sleep_for)
        else:
            await asyncio.sleep(sleep_for)


ReconnectFSM = _ReconnectFSM


__all__ = ["ReconnectFSM"]
