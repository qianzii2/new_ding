# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""滑动窗口限流器 - 纯 Python 实现."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


class SlidingWindowRateLimiter:
    """纯 Python 滑动窗口限流器.

    Attributes:
        _max: 每分钟最大允许次数.
        _window_seconds: 窗口时间(秒).
    """

    def __init__(
        self,
        *,
        max_per_minute: int = 30,
        window_seconds: float = 60.0,
    ) -> None:
        if max_per_minute <= 0:
            raise ValueError(f"max_per_minute must be > 0, got {max_per_minute}")
        self._max = max_per_minute
        self._window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(lambda: deque())
        self._lock = asyncio.Lock()
        self._check_count = 0  # 定期清理计数器

    @property
    def max_per_minute(self) -> int:
        """公开读: 每分钟最大允许次数."""
        return self._max

    @max_per_minute.setter
    def max_per_minute(self, value: int) -> None:
        """公开写阈值（无锁，简单赋值）."""
        self._max = int(value)

    async def check(
        self,
        env: Envelope,
    ) -> tuple[bool, str | None]:
        """判断 envelope 是否允许通过.

        Args:
            env: 待判断的 envelope.

        Returns:
            tuple[bool, str | None]: (allow, reason); reason 在拒绝时为 "rate_limit".
        """
        if env.source is None:
            return True, None

        key = f"{env.source.kind.value}:{env.source.name}"
        async with self._lock:
            bucket = self._buckets[key]
            now = time.time()
            cutoff = now - self._window_seconds

            # 清理过期条目
            while bucket and bucket[0] < cutoff:
                bucket.popleft()

            if len(bucket) >= self._max:
                return False, "rate_limit"

            bucket.append(now)
            # 每 100 次 check 全局清理一次空桶，防止内存泄漏
            self._check_count += 1
            if self._check_count % 100 == 0:
                empty = [k for k, v in self._buckets.items() if not v]
                for k in empty:
                    del self._buckets[k]
        return True, None

    def apply_config(self, **kwargs: Any) -> None:
        """应用配置更新, 实现 GuardPillar.apply_config 协议."""
        if "max_per_minute" in kwargs:
            self._max = kwargs["max_per_minute"]

    def get_usage(self, env: Envelope) -> int:
        """获取当前使用量（无锁，近似值）."""
        if env.source is None:
            return 0
        key = f"{env.source.kind.value}:{env.source.name}"
        bucket = self._buckets.get(key)
        if bucket is None:
            return 0
        return len(bucket)

    def reset_all(self) -> None:
        """清空所有 source 的桶计数."""
        self._buckets.clear()


def create_limiter(
    *,
    max_per_minute: int = 30,
    window_seconds: float = 60.0,
) -> SlidingWindowRateLimiter:
    """创建限流器."""
    return SlidingWindowRateLimiter(
        max_per_minute=max_per_minute,
        window_seconds=window_seconds,
    )


__all__ = [
    "SlidingWindowRateLimiter",
    "create_limiter",
]