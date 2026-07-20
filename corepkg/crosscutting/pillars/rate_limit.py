# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SlidingWindowRateLimiter - PR-5 滑动窗口限流."""

from __future__ import annotations

import time
from collections import deque
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


# 滑窗长度, 单位秒.
_WINDOW_SECONDS = 60.0


class _SlidingWindowRateLimiter:
    """按 envelope.source.name 做 60 秒滑窗限流.

    设计:
    - 每个 (source.kind, source.name) 独立计数.
    - 默认 N 次/分钟, 超出返回拒绝 + reason="rate_limit".
    - 内存版, 无外部依赖; 生产可替换 Redis.

    Args:
        max_per_minute: 每分钟最大允许次数.
    """

    def __init__(self, *, max_per_minute: int = 30) -> None:
        self._max = max_per_minute
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._now = time.monotonic

    def check(self, env: Envelope) -> tuple[bool, str | None]:
        """判断 envelope 是否允许通过.

        Args:
            env: 待判断的 envelope.

        Returns:
            tuple[bool, str | None]: (allow, reason); reason 在拒绝时为 "rate_limit".
        """
        if env.source is None:
            return True, None
        key = (env.source.kind.value, env.source.name)
        bucket = self._buckets.setdefault(key, deque(maxlen=self._max + 5))
        now = self._now()
        # 滑窗之前的扔掉
        while bucket and now - bucket[0] > _WINDOW_SECONDS:
            bucket.popleft()
        if len(bucket) >= self._max:
            return False, "rate_limit"
        bucket.append(now)
        return True, None


SlidingWindowRateLimiter = _SlidingWindowRateLimiter


__all__ = ["SlidingWindowRateLimiter"]
