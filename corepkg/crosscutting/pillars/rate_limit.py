"""SlidingWindowRateLimiter - PR-5 滑动窗口限流。"""

from __future__ import annotations

import time
from collections import deque
from typing import Deque

from ...contracts.envelope import Envelope


class SlidingWindowRateLimiter:
    """按 envelope.source.name 做 60 秒滑窗限流。

    设计:
    - 每个 (source.kind, source.name) 独立计数。
    - 默认 N 次/分钟,超出返回拒绝 + reason="rate_limit"。
    - 内存版,无外部依赖;生产可替换 Redis。
    """

    def __init__(self, *, max_per_minute: int = 30) -> None:
        self._max = max_per_minute
        self._buckets: dict[tuple[str, str], Deque[float]] = {}
        self._now = time.monotonic

    def check(self, env: Envelope) -> tuple[bool, str | None]:
        if env.source is None:
            return True, None
        key = (env.source.kind.value, env.source.name)
        bucket = self._buckets.setdefault(key, deque(maxlen=self._max + 5))
        now = self._now()
        # 60 秒之前的扔掉
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= self._max:
            return False, "rate_limit"
        bucket.append(now)
        return True, None


__all__ = ["SlidingWindowRateLimiter"]
