# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SlidingWindowRateLimiter - 滑动窗口限流."""

from __future__ import annotations

import time
from collections import deque
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope

# 尝试导入 Rust 加速版本
_RUST_AVAILABLE = False
try:
    from corepkg.crosscutting.pillars.rate_limit_corecore import (
        SlidingWindowRateLimiter as _RustRateLimiter,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

# 如果 Rust 可用，直接导出 Rust 版本（类名已通过适配层去除 Py 前缀）
if _RUST_AVAILABLE:
    SlidingWindowRateLimiter = _RustRateLimiter

else:
    # 滑窗长度, 单位秒.
    _WINDOW_SECONDS = 60.0

    class SlidingWindowRateLimiter:  # type: ignore[no-redef]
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

        @property
        def max_per_minute(self) -> int:
            """公开读: 每分钟最大允许次数."""
            return self._max

        @max_per_minute.setter
        def max_per_minute(self, value: int) -> None:
            """公开写阈值."""
            self._max = value

        def check(self, env: Envelope) -> tuple[bool, str | None]:
            """判断 envelope 是否允许通过."""
            if env.source is None:
                return True, None
            key = (env.source.kind.value, env.source.name)
            bucket = self._buckets.setdefault(key, deque(maxlen=self._max + 5))
            now = self._now()
            while bucket and now - bucket[0] > _WINDOW_SECONDS:
                bucket.popleft()
            if len(bucket) >= self._max:
                return False, "rate_limit"
            bucket.append(now)
            return True, None


RUST_AVAILABLE = _RUST_AVAILABLE

__all__ = ["SlidingWindowRateLimiter", "RUST_AVAILABLE"]
