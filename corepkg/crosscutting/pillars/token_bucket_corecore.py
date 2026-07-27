# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore 适配层 - token_bucket 模块

当 corecore Rust 扩展可用时，使用 Rust 后端加速；
否则回退到纯 Python 实现。

注意：
- Rust 导出的类名带有 Py 前缀（如 PyTokenBucketRateLimiter），Python 适配层会去掉前缀
- Rust 版本的 TokenBucket 接受 (kind, name) 元组，
  此包装器适配为接受 Envelope 对象
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import (
        PyTokenBucketRateLimiter as _RustRateLimiter,
        create_token_bucket as _create_token_bucket,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


# 如果 Rust 可用，创建一个适配层来接受 Envelope
if _RUST_AVAILABLE:
    class TokenBucketRateLimiter:
        """Rust TokenBucketRateLimiter 的包装器.

        将 Python API (接受 Envelope) 适配到 Rust API (接受 kind, name).
        """

        def __init__(
            self,
            *,
            rate: float = 0.5,
            capacity: int = 30,
        ) -> None:
            self._impl = _RustRateLimiter(rate=rate, capacity=capacity)

        def check(
            self,
            env: Envelope,
        ) -> tuple[bool, str | None]:
            """判断 envelope 是否允许通过."""
            if env.source is None:
                return True, None
            result = self._impl.check(env.source.kind.value, env.source.name)
            if result.allowed:
                return True, None
            return False, result.reason

        def get_usage(self, env: Envelope) -> int:
            """获取当前使用量."""
            if env.source is None:
                return 0
            return max(0, self._impl.get_usage(env.source.kind.value, env.source.name))

    def create_limiter(
        *,
        rate: float = 0.5,
        capacity: int = 30,
    ) -> TokenBucketRateLimiter:
        """创建限流器."""
        return TokenBucketRateLimiter(rate=rate, capacity=capacity)

else:
    # Python 回退：使用简化的 deque 实现（和 SlidingWindow 类似）
    import time
    from collections import deque

    class TokenBucketRateLimiter:  # type: ignore[no-redef]
        """纯 Python 回退版本 - Token Bucket 算法."""

        def __init__(
            self,
            *,
            rate: float = 0.5,
            capacity: int = 30,
        ) -> None:
            self._rate = rate
            self._capacity = capacity
            self._buckets: dict[tuple[str, str], tuple[float, float]] = {}  # (tokens, last_update)
            self._now = time.monotonic

        def check(
            self,
            env: Envelope,
        ) -> tuple[bool, str | None]:
            """判断 envelope 是否允许通过."""
            if env.source is None:
                return True, None
            key = (env.source.kind.value, env.source.name)
            now = self._now()
            tokens, last_update = self._buckets.get(key, (float(self._capacity), now))
            elapsed = now - last_update
            tokens = min(self._capacity, tokens + elapsed * self._rate)
            if tokens >= 1.0:
                tokens -= 1.0
                self._buckets[key] = (tokens, now)
                return True, None
            self._buckets[key] = (tokens, now)
            return False, "rate_limit"

        def get_usage(self, env: Envelope) -> int:
            """获取当前使用量."""
            if env.source is None:
                return 0
            key = (env.source.kind.value, env.source.name)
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
    "RUST_AVAILABLE",
]

RUST_AVAILABLE = _RUST_AVAILABLE
