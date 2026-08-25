# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""令牌桶限流器 - 纯 Python 实现."""

from __future__ import annotations

import time
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


class TokenBucketRateLimiter:
    """纯 Python 令牌桶限流器.

    令牌以恒定速率填充, 桶有容量上限.
    """

    def __init__(
        self,
        *,
        rate: float = 0.5,
        capacity: int = 30,
    ) -> None:
        if rate <= 0:
            raise ValueError(f"rate must be > 0, got {rate}")
        if capacity <= 0:
            raise ValueError(f"capacity must be > 0, got {capacity}")
        self._rate = float(rate)
        self._capacity = capacity
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_refill)
        self._lock = threading.Lock()

    def check(
        self,
        env: Envelope,
    ) -> tuple[bool, str | None]:
        """判断 envelope 是否允许通过."""
        if env.source is None:
            return True, None

        key = f"{env.source.kind.value}:{env.source.name}"
        with self._lock:
            now = time.time()

            tokens, last_refill = self._buckets.get(key, (float(self._capacity), now))
            elapsed = now - last_refill
            tokens = min(float(self._capacity), tokens + elapsed * self._rate)
            self._buckets[key] = (tokens, now)

            if tokens < 1.0:
                return False, "rate_limit"

            self._buckets[key] = (tokens - 1.0, now)
        return True, None

    def apply_config(self, **kwargs: Any) -> None:
        """应用配置更新."""
        with self._lock:
            if "rate" in kwargs:
                self._rate = float(kwargs["rate"])
            if "capacity" in kwargs:
                self._capacity = int(kwargs["capacity"])

    def get_usage(self, env: Envelope) -> int:
        """获取当前使用量."""
        if env.source is None:
            return 0
        key = f"{env.source.kind.value}:{env.source.name}"
        with self._lock:
            tokens, _ = self._buckets.get(key, (float(self._capacity), 0.0))
            return max(0, self._capacity - int(tokens))


def create_limiter(
    *,
    rate: float = 0.5,
    capacity: int = 30,
) -> TokenBucketRateLimiter:
    """创建限流器."""
    return TokenBucketRateLimiter(rate=rate, capacity=capacity)


__all__ = [
    "TokenBucketRateLimiter",
    "create_limiter",
]