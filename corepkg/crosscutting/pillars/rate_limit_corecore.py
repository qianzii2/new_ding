# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore 适配层 - rate_limit 模块

当 corecore Rust 扩展可用时，使用 Rust 后端加速；
否则回退到纯 Python 实现。

注意：
- Rust 导出的类名带有 Py 前缀（如 PySlidingWindowRateLimiter），Python 适配层会去掉前缀
- Rust 版本 SlidingWindowRateLimiter 接受 (kind, name) 元组，
  此包装器适配为接受 Envelope 对象
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import (
        PySlidingWindowRateLimiter as _RustRateLimiter,
        create_rate_limiter as _create_rate_limiter,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


# 如果 Rust 可用，创建一个适配层来接受 Envelope
if _RUST_AVAILABLE:
    class SlidingWindowRateLimiter:
        """Rust SlidingWindowRateLimiter 的包装器.

        将 Python API (接受 Envelope) 适配到 Rust API (接受 kind, name).
        """

        def __init__(
            self,
            *,
            max_per_minute: int = 30,
            window_seconds: float = 60.0,
        ) -> None:
            self._impl = _RustRateLimiter(
                max_per_window=max_per_minute,
                window_seconds=window_seconds,
            )

        def check(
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
            result = self._impl.check(env.source.kind.value, env.source.name)
            if result.allowed:
                return True, None
            return False, result.reason

        def get_usage(self, env: Envelope) -> int:
            """获取当前使用量."""
            if env.source is None:
                return 0
            return self._impl.get_usage(env.source.kind.value, env.source.name)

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

else:
    # Python 回退：使用原始的 SlidingWindowRateLimiter
    from .rate_limit import SlidingWindowRateLimiter as _PythonRateLimiter

    class SlidingWindowRateLimiter(_PythonRateLimiter):
        """Python 回退版本."""
        pass

    def create_limiter(
        *,
        max_per_minute: int = 30,
        window_seconds: float = 60.0,
    ) -> SlidingWindowRateLimiter:
        """创建限流器."""
        return SlidingWindowRateLimiter(max_per_minute=max_per_minute)


__all__ = [
    "SlidingWindowRateLimiter",
    "create_limiter",
    "RUST_AVAILABLE",
]

RUST_AVAILABLE = _RUST_AVAILABLE
