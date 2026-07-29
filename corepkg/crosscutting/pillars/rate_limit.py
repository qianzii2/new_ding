# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""滑动窗口限流器 - 纯 Rust 实现.

本模块完全依赖 corecore Rust 扩展，不包含任何 Python fallback。
如果 corecore 未正确编译，导入此模块将失败。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

# 直接从 corecore 导入 Rust 实现
from corecore import (
    SlidingWindowRateLimiter as _RustRateLimiter,
)

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


# =============================================================================
# Rust SlidingWindowRateLimiter 适配层
# =============================================================================


class SlidingWindowRateLimiter:
    """Rust SlidingWindowRateLimiter 的同步兼容包装器.

    将 Python API (接受 Envelope) 适配到 Rust API (接受 kind, name)。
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
        self._max = max_per_minute
        self._window_seconds = window_seconds

    @property
    def max_per_minute(self) -> int:
        """公开读: 每分钟最大允许次数."""
        return self._max

    @max_per_minute.setter
    def max_per_minute(self, value: int) -> None:
        """公开写阈值."""
        self._max = value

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

    def apply_config(self, **kwargs: Any) -> None:
        """应用配置更新, 实现 GuardPillar.apply_config 协议.

        支持的参数:
            max_per_minute (int): 每分钟最大请求数.
        """
        if "max_per_minute" in kwargs:
            self._max = kwargs["max_per_minute"]

    def get_usage(self, env: Envelope) -> int:
        """获取当前使用量."""
        if env.source is None:
            return 0
        return self._impl.get_usage(env.source.kind.value, env.source.name)

    def reset_all(self) -> None:
        """清空所有 source 的桶计数."""
        self._impl.reset_all()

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
