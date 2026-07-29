# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""熔断器与重试 - 纯 Rust 实现.

本模块完全依赖 corecore Rust 扩展，不包含任何 Python fallback。
如果 corecore 未正确编译，导入此模块将失败。
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


# 直接从 corecore 导入 Rust 实现
from corecore import (
    CircuitBreaker as _RustCircuitBreaker,
    CircuitBreakerRegistry as _RustCircuitBreakerRegistry,
)

# 随机源（避免 random 模块被 S311 警告）
_RANDOM = random.SystemRandom()


# =============================================================================
# Rust CircuitBreaker 包装器
# =============================================================================


class CircuitBreaker:
    """Rust CircuitBreaker 的同步兼容包装器.

    解决 API 差异:
    1. Rust can_proceed() 返回 (bool, str) tuple → bool。
    2. Rust record_success/record_failure 签名正确，透传。
    3. 支持 config=CircuitBreakerConfig 兼容旧代码。
    """

    __slots__ = ("_cb", "_name")

    def __init__(
        self,
        name: str,
        *,
        config: CircuitBreakerConfig | None = None,
        **kwargs: Any,
    ) -> None:
        # 兼容 config= 和直接参数两种方式
        if config is not None:
            kwargs.setdefault("failure_threshold", config.failure_threshold)
            kwargs.setdefault("success_threshold", config.success_threshold)
            kwargs.setdefault("recovery_timeout_secs", config.recovery_timeout)
        self._cb = _RustCircuitBreaker(name=name, **kwargs)
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    async def can_proceed(self) -> bool:
        """检查是否可以继续执行请求."""
        allowed, _reason = await self._cb.can_proceed()
        return allowed

    async def record_success(self) -> None:
        """记录成功."""
        await self._cb.record_success()

    async def record_failure(self) -> None:
        """记录失败."""
        await self._cb.record_failure()

    async def get_state(self) -> object:
        """获取熔断器状态."""
        return await self._cb.get_state()

    async def reset(self) -> None:
        """重置熔断器."""
        await self._cb.reset()


class CircuitBreakerRegistry:
    """Rust CircuitBreakerRegistry 的包装器."""

    __slots__ = ("_reg",)

    def __init__(
        self,
        *,
        config: CircuitBreakerConfig | None = None,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
    ) -> None:
        if config is not None:
            failure_threshold = config.failure_threshold
            success_threshold = config.success_threshold
            recovery_timeout_secs = config.recovery_timeout
        self._reg = _RustCircuitBreakerRegistry(
            failure_threshold=failure_threshold,
            success_threshold=success_threshold,
            recovery_timeout_secs=recovery_timeout_secs,
        )

    def get_or_create(self, name: str) -> CircuitBreaker:
        """按名称获取或创建熔断器."""
        cb = self._reg.get_or_create(name)
        return CircuitBreaker(
            name=name,
            failure_threshold=cb.failure_threshold,
            success_threshold=cb.success_threshold,
            recovery_timeout_secs=cb.recovery_timeout_secs,
        )


# 类型别名
CircuitState = object  # 未使用，保留兼容


class CircuitOpenError(Exception):
    """熔断器打开异常.

    注意: 这是 Python 侧的异常类，用于兼容 try/except 语法。
    Rust 抛出 corecore.CircuitOpenError 时会被此包装。
    """

    def __init__(self, message: str = "", breaker_name: str = "") -> None:
        self.message = message
        self.breaker_name = breaker_name
        super().__init__(message)


# =============================================================================
# 配置类
# =============================================================================


@dataclass
class RetryConfig:
    """重试配置."""

    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0
    backoff_factor: float = 2.0
    jitter: float = 0.3

    def calculate_delay(self, attempt: int) -> float:
        """计算退避延迟."""
        delay = min(
            self.base_delay * (self.backoff_factor**attempt),
            self.max_delay,
        )
        jitter_range = delay * self.jitter
        return delay + _RANDOM.uniform(-jitter_range, jitter_range)


@dataclass
class CircuitBreakerConfig:
    """熔断器配置."""

    failure_threshold: int = 5
    success_threshold: int = 2
    recovery_timeout: float = 30.0


# =============================================================================
# 重试逻辑
# =============================================================================


async def with_retry[T](
    coro: Callable[[], Awaitable[T]],
    config: RetryConfig | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> T:
    """带重试和熔断的调用包装器."""
    cfg = config or RetryConfig()

    for attempt in range(cfg.max_attempts):
        if circuit_breaker and not await circuit_breaker.can_proceed():
            breaker_name = circuit_breaker.name
            msg = f"Circuit open: '{breaker_name}'"
            raise CircuitOpenError(message=msg, breaker_name=breaker_name)

        try:
            result = await coro()
        except CircuitOpenError:
            raise
        except Exception as e:
            if circuit_breaker:
                await circuit_breaker.record_failure()

            if attempt >= cfg.max_attempts - 1:
                raise e

            delay = cfg.calculate_delay(attempt)
            await asyncio.sleep(delay)
        else:
            if circuit_breaker:
                await circuit_breaker.record_success()
            return result


# =============================================================================
# 工厂函数
# =============================================================================


def create_breaker(
    name: str,
    *,
    failure_threshold: int = 5,
    success_threshold: int = 2,
    recovery_timeout_secs: float = 30.0,
) -> CircuitBreaker:
    """创建熔断器."""
    return CircuitBreaker(
        name=name,
        failure_threshold=failure_threshold,
        success_threshold=success_threshold,
        recovery_timeout_secs=recovery_timeout_secs,
    )


def create_registry(
    *,
    failure_threshold: int = 5,
    success_threshold: int = 2,
    recovery_timeout_secs: float = 30.0,
) -> CircuitBreakerRegistry:
    """创建熔断器注册表."""
    return CircuitBreakerRegistry(
        failure_threshold=failure_threshold,
        success_threshold=success_threshold,
        recovery_timeout_secs=recovery_timeout_secs,
    )


__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "CircuitState",
    "RetryConfig",
    "create_breaker",
    "create_registry",
    "with_retry",
]
