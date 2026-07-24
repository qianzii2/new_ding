# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore 适配层 - resilience 模块

当 corecore Rust 扩展可用时，使用 Rust 后端加速；
否则回退到纯 Python 实现。

注意：
- Rust 导出的类名带有 Py 前缀（如 PyCircuitBreaker），Python 适配层会去掉前缀
- Rust 版本的 CircuitBreaker 使用异步 API（async/await），与 Python 版本兼容
- Rust 版本提供了 CircuitBreakerRegistry 用于管理多个熔断器
- Rust 版本 get_state() 返回 PyCircuitState（包含 state/failure_count/
  success_count/last_failure_elapsed），而 Python 版本的 CircuitState 是枚举。
  两者命名相同但语义不同，适配层已通过导入区分。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import (
        PyCircuitBreaker as _RustCircuitBreaker,
        PyCircuitBreakerRegistry as _RustCircuitBreakerRegistry,
        PyCircuitState as _RustCircuitState,
        PyCircuitOpenError as _RustCircuitOpenError,
        create_circuit_breaker as _create_circuit_breaker,
        create_circuit_breaker_registry as _create_circuit_breaker_registry,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable


# 如果 Rust 不可用，导入 Python 版本的组件
if not _RUST_AVAILABLE:
    import asyncio
    import random
    from dataclasses import dataclass
    from enum import Enum, auto

    _RANDOM = random.SystemRandom()

    class CircuitState(Enum):
        """熔断器状态机 (Python 回退用)."""
        CLOSED = auto()
        OPEN = auto()
        HALF_OPEN = auto()


    @dataclass
    class RetryConfig:
        """重试配置."""
        max_attempts: int = 3
        base_delay: float = 1.0
        max_delay: float = 30.0
        backoff_factor: float = 2.0
        jitter: float = 0.3

        def calculate_delay(self, attempt: int) -> float:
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


    class CircuitOpenError(Exception):
        """熔断打开时抛出的异常 (Python 回退用)."""
        pass


# 如果 Rust 可用，使用 Rust 版本
if _RUST_AVAILABLE:
    CircuitBreaker = _RustCircuitBreaker  # type: ignore
    CircuitBreakerRegistry = _RustCircuitBreakerRegistry  # type: ignore
    CircuitState = _RustCircuitState  # type: ignore[assignment]
    CircuitOpenError = _RustCircuitOpenError  # type: ignore
    # Rust 版本没有 RetryConfig 和 CircuitBreakerConfig，从 Python 导入
    from .resilience import RetryConfig, CircuitBreakerConfig

    def create_breaker(
        name: str,
        *,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
    ) -> _RustCircuitBreaker:
        """创建熔断器."""
        return _RustCircuitBreaker(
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
    ) -> _RustCircuitBreakerRegistry:
        """创建熔断器注册表."""
        return _RustCircuitBreakerRegistry(
            failure_threshold=failure_threshold,
            success_threshold=success_threshold,
            recovery_timeout_secs=recovery_timeout_secs,
        )

else:
    # Python 回退：使用原始的 resilience 模块
    from .resilience import (
        CircuitBreaker as _PythonCircuitBreaker,
        CircuitOpenError as _PythonCircuitOpenError,
        CircuitBreakerConfig as _PythonCircuitBreakerConfig,
        RetryConfig as _PythonRetryConfig,
        CircuitState as _PythonCircuitState,
        with_retry as _python_with_retry,
    )

    CircuitBreaker = _PythonCircuitBreaker
    CircuitBreakerRegistry = None  # Python 版本没有 Registry
    CircuitOpenError = _PythonCircuitOpenError
    CircuitState = _PythonCircuitState
    RetryConfig = _PythonRetryConfig
    CircuitBreakerConfig = _PythonCircuitBreakerConfig

    def create_breaker(
        name: str,
        *,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
    ) -> _PythonCircuitBreaker:
        """创建熔断器."""
        config = _PythonCircuitBreakerConfig(
            failure_threshold=failure_threshold,
            success_threshold=success_threshold,
            recovery_timeout=recovery_timeout_secs,
        )
        return _PythonCircuitBreaker(name=name, config=config)

    def create_registry(
        *,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
    ) -> None:
        """Python 版本不支持 Registry."""
        return None

    # 导出 Python 版本的 with_retry
    def with_retry[T](
        coro: Callable[[], Awaitable[T]],
        config: _PythonRetryConfig | None = None,
        circuit_breaker: _PythonCircuitBreaker | None = None,
    ) -> Awaitable[T]:
        return _python_with_retry(coro, config, circuit_breaker)


__all__ = [
    "CircuitBreaker",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "CircuitState",
    "CircuitBreakerConfig",
    "RetryConfig",
    "create_breaker",
    "create_registry",
    "with_retry",
    "RUST_AVAILABLE",
]

RUST_AVAILABLE = _RUST_AVAILABLE
