# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ReconnectFSM - WebSocket / 长连接重连状态机.

- 4 个状态: CONNECTING -> CONNECTED -> BACKOFF -> CONNECTING | STOPPED
- 指数退避 + jitter, 默认 base=3s, max=60s, jitter=30%
- run(connect_fn, on_connected) 自动循环, 直到 stop()
- sleep 统一走 anyio.sleep (asyncio 后端下等价 asyncio.sleep, 且可被取消)
"""

from __future__ import annotations

import contextlib
from collections.abc import Awaitable, Callable
from enum import StrEnum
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


class ReconnectState(StrEnum):
    """ReconnectFSM 状态枚举."""
    CONNECTING = "connecting"
    CONNECTED = "connected"
    BACKOFF = "backoff"
    STOPPED = "stopped"


class ReconnectFSM:
    """CONNECTING -> CONNECTED -> BACKOFF -> CONNECTING | STOPPED.

    Args:
        base_delay: 起始退避秒数.
        max_delay: 最大退避秒数.
        jitter: 抖动比例 (0~1).
    """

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
        self.state = ReconnectState.CONNECTING
        self._stopped = False
        self._current_delay = base_delay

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
            self.state = ReconnectState.CONNECTING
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

            self.state = ReconnectState.CONNECTED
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
                # 关闭异常后的 ws 连接, 防止资源泄漏.
                # 即使 ws 已断开, close() 也是安全的 no-op.
                with contextlib.suppress(Exception):
                    await ws.close()
                await self._sleep_backoff(delay)
                delay = min(delay * 2, self.max_delay)
                self._current_delay = delay

        self.state = ReconnectState.STOPPED

    async def _sleep_backoff(self, base: float) -> None:
        """带 jitter 的退避 sleep, 统一走 anyio.sleep.

        P0-8 fix: 历史实现 ``sleep_for = base + uniform(-jitter, +jitter)``
        不 clamp 到 ``max_delay``, 当 base 接近 max_delay 时, jitter 可能
        让 sleep 远超 max_delay (eg. base=30, jitter=±9 -> sleep 可能达 39s).

        现在: 先按 max_delay clamp base, 再加 jitter, 最后再次 clamp 到
        max_delay 并保证非负.

        Args:
            base: 退避基准秒数.
        """
        if self._stopped:
            return
        self.state = ReconnectState.BACKOFF
        # clamp base 防止上游传入超界值
        safe_base = min(max(0.0, base), self.max_delay)
        jitter = safe_base * self.jitter
        sleep_for = safe_base + _JITTER_RNG.uniform(-jitter, jitter)
        # 再 clamp 一次, 防止 jitter 后超界
        sleep_for = max(0.0, min(sleep_for, self.max_delay))
        await anyio.sleep(sleep_for)


__all__ = ["ReconnectFSM", "ReconnectState"]
