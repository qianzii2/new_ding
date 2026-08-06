# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""令牌桶限流器 - 纯 Rust 实现.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将失败.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

# 直接从 corecore 导入 Rust 实现(双探针兼容)
_RUST_TOKEN_BUCKET: Any = None
for _candidate in ("TokenBucketRateLimiter", "PyTokenBucketRateLimiter"):
    try:
        import corecore as _corecore_mod

        _RUST_TOKEN_BUCKET = getattr(_corecore_mod, _candidate, None)
        if _RUST_TOKEN_BUCKET is not None:
            break
    except ImportError:
        continue


if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope


# =============================================================================
# Rust TokenBucketRateLimiter 适配层
# =============================================================================


class TokenBucketRateLimiter:
    """Rust TokenBucketRateLimiter 的同步兼容包装器.

    将 Python API (接受 Envelope) 适配到 Rust API (接受 kind, name).

    Attributes:
        _impl: Rust 限流器实现.
        _capacity: 桶容量.
    """

    def __init__(
        self,
        *,
        rate: float = 0.5,
        capacity: int = 30,
    ) -> None:
        if _RUST_TOKEN_BUCKET is None:
            msg = "corecore Rust 扩展未正确编译,TokenBucketRateLimiter 不可用"
            raise ImportError(msg)
        self._impl = _RUST_TOKEN_BUCKET(rate=rate, capacity=capacity)
        self._rate = float(rate)
        self._capacity = capacity

    def check(
        self,
        env: Envelope,
    ) -> tuple[bool, str | None]:
        """判断 envelope 是否允许通过.

        Args:
            env: envelope.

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
            rate (float): 每秒产生 token 数.
            capacity (int): 桶容量.

        WARNING: 历史 bug 修复 -- 早期版本把 ``rate`` 错写到
        ``self._capacity`` 字段 (rate=浮点 token/s 与 capacity=整型桶大小互窜).
        现拆分到 ``self._rate`` / ``self._capacity`` 并下发到 Rust 侧.
        """
        if "rate" in kwargs:
            new_rate = float(kwargs["rate"])
            self._rate = new_rate
            setter = getattr(self._impl, "set_rate", None)
            if callable(setter):
                setter(new_rate)
        if "capacity" in kwargs:
            new_cap = int(kwargs["capacity"])
            self._capacity = new_cap
            setter = getattr(self._impl, "set_capacity", None)
            if callable(setter):
                setter(new_cap)

    def get_usage(self, env: Envelope) -> int:
        """获取当前使用量.

        Args:
            env: envelope.

        Returns:
            int: 已消耗 token 估算值.
        """
        if env.source is None:
            return 0
        remaining = self._impl.get_usage(env.source.kind.value, env.source.name)
        return max(0, self._capacity - int(remaining))


def create_limiter(
    *,
    rate: float = 0.5,
    capacity: int = 30,
) -> TokenBucketRateLimiter:
    """创建限流器.

    Args:
        rate: 每秒产生 token 数.
        capacity: 桶容量.

    Returns:
        TokenBucketRateLimiter: 限流器实例.
    """
    return TokenBucketRateLimiter(rate=rate, capacity=capacity)


__all__ = [
    "TokenBucketRateLimiter",
    "create_limiter",
]
