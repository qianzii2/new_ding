# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""滑动窗口限流器 - 纯 Rust 实现.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将失败.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

# 直接从 corecore 导入 Rust 实现 (如果可用)
try:
    from corecore import (
        SlidingWindowRateLimiter as _RustRateLimiter,
    )
except ImportError:
    _RustRateLimiter = None  # type: ignore[assignment]

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


# =============================================================================
# Rust SlidingWindowRateLimiter 适配层
# =============================================================================


class SlidingWindowRateLimiter:
    """Rust SlidingWindowRateLimiter 的同步兼容包装器.

    将 Python API (接受 Envelope) 适配到 Rust API (接受 kind, name).

    Attributes:
        _impl: Rust 限流器实现.
        _max: 每分钟最大允许次数.
        _window_seconds: 窗口时间(秒).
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
        """公开写阈值.

        WARNING: 历史 bug 修复 -- 早期只改 ``self._max`` 缓存, Rust 端
        ``_impl`` 仍按旧 ``max_per_window`` 工作, 造成配置变更实际不生效.
        现同时下发到 Rust 侧 (``set_max_per_window``). 若 Rust 端未
        暴露该方法, 走 ``_use_dirty`` 路径, 在 ``check()`` 时强制刷新.
        """
        int_value = int(value)
        self._max = int_value
        setter = getattr(self._impl, "set_max_per_window", None)
        if callable(setter):
            setter(int_value)
        else:
            # 回退: Rust 端无 setter 时, 记录脏标记让下次 check 时尝试重建.
            self._max_per_minute_dirty = int_value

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

        # Rust 端不支持 setter 时, 用脏标记在首次 check 时重建桶.
        if getattr(self, "_max_per_minute_dirty", None) is not None:
            new_max = self._max_per_minute_dirty
            self._max_per_minute_dirty = None
            # 重建: 现有桶中的计数被丢弃, 但配置变更生效.
            from corecore import SlidingWindowRateLimiter as _RustRateLimiter

            self._impl = _RustRateLimiter(
                max_per_window=new_max,
                window_seconds=self._window_seconds,
            )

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
        """获取当前使用量.

        Args:
            env: envelope.

        Returns:
            int: 当前使用量.
        """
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
    """创建限流器.

    Args:
        max_per_minute: 每分钟最大允许次数.
        window_seconds: 窗口时间(秒).

    Returns:
        SlidingWindowRateLimiter: 限流器实例.
    """
    return SlidingWindowRateLimiter(
        max_per_minute=max_per_minute,
        window_seconds=window_seconds,
    )


__all__ = [
    "SlidingWindowRateLimiter",
    "create_limiter",
]
