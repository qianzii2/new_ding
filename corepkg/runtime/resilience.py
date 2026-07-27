# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""轻量级重试 + 熔断器,无外部依赖.

Usage:
    from corepkg.runtime.resilience import (
        CircuitBreaker, RetryConfig, CircuitBreakerConfig,
        with_retry, CircuitOpenError,
    )

    # 熔断器(按 peer 独立)
    dingtalk_breaker = CircuitBreaker(name="dingtalk")

    # 调用
    try:
        result = await with_retry(
            lambda: peer.send_text(...),
            config=RetryConfig(max_attempts=3),
            circuit_breaker=dingtalk_breaker,
        )
    except CircuitOpenError:
        logger.warning("熔断打开,拒绝请求")
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, Never

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

logger = get_logger(__name__)

# jitter 用系统随机源(避免 random 模块被 S311 警告)
_RANDOM = random.SystemRandom()

# 尝试导入 Rust 加速版本
_RUST_AVAILABLE = False
try:
    from corepkg.runtime.resilience_corecore import (
        CircuitBreaker as _RustCircuitBreaker,
        CircuitState as _RustCircuitState,
        CircuitOpenError as _RustCircuitOpenError,
        RetryConfig as _RustRetryConfig,
        CircuitBreakerConfig as _RustCircuitBreakerConfig,
        with_retry as _rust_with_retry,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass


if _RUST_AVAILABLE:
    # Rust 版本：直接使用从 resilience_corecore 导入的类型
    CircuitState = _RustCircuitState
    CircuitOpenError = _RustCircuitOpenError
    RetryConfig = _RustRetryConfig
    CircuitBreakerConfig = _RustCircuitBreakerConfig
    CircuitBreaker = _RustCircuitBreaker
    with_retry = _rust_with_retry

else:
    # Python 回退版本
    class CircuitState(Enum):
        """熔断器状态机."""

        CLOSED = auto()  # 正常,请求通过
        OPEN = auto()  # 熔断,快速失败
        HALF_OPEN = auto()  # 半开,允许探测

    @dataclass
    class RetryConfig:
        """重试配置."""

        max_attempts: int = 3
        base_delay: float = 1.0
        max_delay: float = 30.0
        backoff_factor: float = 2.0
        jitter: float = 0.3  # ±15% 随机抖动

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

        failure_threshold: int = 5  # 连续失败 N 次后熔断
        success_threshold: int = 2  # 半开状态下成功 N 次后恢复
        recovery_timeout: float = 30.0  # 熔断后多久进入半开

    class CircuitOpenError(Exception):
        """熔断打开时抛出的异常."""

    class CircuitBreaker:  # type: ignore[no-redef]
        """熔断器:CLOSED -> OPEN -> HALF_OPEN 状态流转.

        状态说明:
        - CLOSED: 正常状态,请求通过,失败累积
        - OPEN: 熔断状态,快速失败,不调用下游
        - HALF_OPEN: 半开状态,允许探测请求
        """

        def __init__(
            self,
            config: CircuitBreakerConfig | None = None,
            name: str = "default",
        ) -> None:
            self._config = config or CircuitBreakerConfig()
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._success_count = 0
            self._last_failure_time = 0.0
            self._lock = asyncio.Lock()
            self._name = name

        @property
        def state(self) -> CircuitState:
            """当前熔断状态."""
            return self._state

        @property
        def name(self) -> str:
            """熔断器名称."""
            return self._name

        async def can_proceed(self) -> bool:
            """检查是否可以继续执行请求."""
            async with self._lock:
                if self._state == CircuitState.CLOSED:
                    return True

                if self._state == CircuitState.OPEN:
                    elapsed = time.monotonic() - self._last_failure_time
                    if elapsed >= self._config.recovery_timeout:
                        self._state = CircuitState.HALF_OPEN
                        self._success_count = 0
                        logger.info(
                            "[CircuitBreaker] %s: OPEN -> HALF_OPEN (elapsed=%.1fs)",
                            self._name,
                            elapsed,
                        )
                        return True
                    return False

                return True

        async def record_success(self) -> None:
            """记录成功."""
            async with self._lock:
                if self._state == CircuitState.HALF_OPEN:
                    self._success_count += 1
                    if self._success_count >= self._config.success_threshold:
                        self._state = CircuitState.CLOSED
                        self._failure_count = 0
                        self._success_count = 0
                        logger.info("[CircuitBreaker] %s: HALF_OPEN -> CLOSED (recovered)", self._name)
                elif self._state == CircuitState.CLOSED:
                    self._failure_count = max(0, self._failure_count - 1)

        async def record_failure(self) -> None:
            """记录失败."""
            async with self._lock:
                self._failure_count += 1
                self._last_failure_time = time.monotonic()

                if self._state == CircuitState.HALF_OPEN:
                    self._state = CircuitState.OPEN
                    logger.warning(
                        "[CircuitBreaker] %s: HALF_OPEN -> OPEN (probe failed, successes=%d)",
                        self._name,
                        self._success_count,
                    )
                elif self._failure_count >= self._config.failure_threshold:
                    self._state = CircuitState.OPEN
                    logger.warning(
                        "[CircuitBreaker] %s: CLOSED -> OPEN (failures=%d >= threshold=%d)",
                        self._name,
                        self._failure_count,
                        self._config.failure_threshold,
                    )

        def get_stats(self) -> dict[str, Any]:
            """获取熔断器状态(用于监控)."""
            return {
                "name": self._name,
                "state": self._state.name,
                "failure_count": self._failure_count,
                "success_count": self._success_count,
            }

        def reset(self) -> None:
            """把熔断器重置回 CLOSED,清零所有计数."""
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._success_count = 0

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
                msg = f"Circuit breaker '{breaker_name}' is OPEN"
                raise CircuitOpenError(msg)

            try:
                result = await coro()
            except CircuitOpenError:
                raise
            except Exception as e:
                logger.exception(
                    "[Retry] attempt %d/%d failed: %s",
                    attempt + 1,
                    cfg.max_attempts,
                    type(e).__name__,
                )
                if circuit_breaker:
                    await circuit_breaker.record_failure()

                if attempt >= cfg.max_attempts - 1:
                    _raise_original(e)

                delay = cfg.calculate_delay(attempt)
                await asyncio.sleep(delay)
            else:
                if circuit_breaker:
                    await circuit_breaker.record_success()
                return result

        msg = "retry loop exited without capturing an error"
        raise RuntimeError(msg)

    def _raise_original(exc: Exception) -> Never:
        raise exc


RUST_AVAILABLE = _RUST_AVAILABLE

__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitOpenError",
    "CircuitState",
    "RetryConfig",
    "with_retry",
    "RUST_AVAILABLE",
]


class CircuitState(Enum):
    """熔断器状态机."""

    CLOSED = auto()  # 正常,请求通过
    OPEN = auto()  # 熔断,快速失败
    HALF_OPEN = auto()  # 半开,允许探测


@dataclass
class RetryConfig:
    """重试配置."""

    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0
    backoff_factor: float = 2.0
    jitter: float = 0.3  # ±15% 随机抖动

    def calculate_delay(self, attempt: int) -> float:
        """计算退避延迟.

        Args:
            attempt: 第 N 次尝试,从 0 起算。

        Returns:
            float: 实际等待时间(秒),含 jitter 抖动.
        """
        delay = min(
            self.base_delay * (self.backoff_factor**attempt),
            self.max_delay,
        )
        # 添加 jitter
        jitter_range = delay * self.jitter
        return delay + _RANDOM.uniform(-jitter_range, jitter_range)


@dataclass
class CircuitBreakerConfig:
    """熔断器配置."""

    failure_threshold: int = 5  # 连续失败 N 次后熔断
    success_threshold: int = 2  # 半开状态下成功 N 次后恢复
    recovery_timeout: float = 30.0  # 熔断后多久进入半开


class CircuitOpenError(Exception):
    """熔断打开时抛出的异常."""


class _CircuitBreaker:
    """熔断器:CLOSED -> OPEN -> HALF_OPEN 状态流转.

    状态说明:
    - CLOSED: 正常状态,请求通过,失败累积
    - OPEN: 熔断状态,快速失败,不调用下游
    - HALF_OPEN: 半开状态,允许探测请求
    """

    def __init__(
        self,
        config: CircuitBreakerConfig | None = None,
        name: str = "default",
    ) -> None:
        self._config = config or CircuitBreakerConfig()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = 0.0
        self._lock = asyncio.Lock()
        self._name = name

    @property
    def state(self) -> CircuitState:
        """当前熔断状态."""
        return self._state

    @property
    def name(self) -> str:
        """熔断器名称."""
        return self._name

    async def can_proceed(self) -> bool:
        """检查是否可以继续执行请求.

        Returns:
            bool: 允许请求时 True,熔断打开时 False.
        """
        async with self._lock:
            if self._state == CircuitState.CLOSED:
                return True

            if self._state == CircuitState.OPEN:
                # 检查是否应该进入半开
                elapsed = time.monotonic() - self._last_failure_time
                if elapsed >= self._config.recovery_timeout:
                    self._state = CircuitState.HALF_OPEN
                    self._success_count = 0
                    logger.info(
                        "[CircuitBreaker] %s: OPEN -> HALF_OPEN (elapsed=%.1fs)",
                        self._name,
                        elapsed,
                    )
                    return True
                return False

            # 状态为 HALF_OPEN 时允许请求通过进行探测.
            return True

    async def record_success(self) -> None:
        """记录成功."""
        async with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self._config.success_threshold:
                    self._state = CircuitState.CLOSED
                    self._failure_count = 0
                    self._success_count = 0
                    logger.info("[CircuitBreaker] %s: HALF_OPEN -> CLOSED (recovered)", self._name)
            elif self._state == CircuitState.CLOSED:
                # 成功时逐步降低失败计数,避免误判.
                self._failure_count = max(0, self._failure_count - 1)

    async def record_failure(self) -> None:
        """记录失败."""
        async with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.monotonic()

            if self._state == CircuitState.HALF_OPEN:
                # 半开状态失败,回到熔断
                self._state = CircuitState.OPEN
                logger.warning(
                    "[CircuitBreaker] %s: HALF_OPEN -> OPEN (probe failed, successes=%d)",
                    self._name,
                    self._success_count,
                )
            elif self._failure_count >= self._config.failure_threshold:
                self._state = CircuitState.OPEN
                logger.warning(
                    "[CircuitBreaker] %s: CLOSED -> OPEN (failures=%d >= threshold=%d)",
                    self._name,
                    self._failure_count,
                    self._config.failure_threshold,
                )

    def get_stats(self) -> dict[str, Any]:
        """获取熔断器状态(用于监控).

        Returns:
            dict[str, Any]: 包含 name/state/failure_count/success_count 的字典.
        """
        return {
            "name": self._name,
            "state": self._state.name,
            "failure_count": self._failure_count,
            "success_count": self._success_count,
        }

    def reset(self) -> None:
        """把熔断器重置回 CLOSED,清零所有计数.

        主要用于管理面(测试或运维).不会触碰 ``_last_failure_time``,
        因为重置后下一次 ``can_proceed`` 总是放行,时间戳本身无意义.
        """
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0


async def with_retry[T](
    coro: Callable[[], Awaitable[T]],
    config: RetryConfig | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> T:
    """带重试和熔断的调用包装器.

    流程:
    1. 检查熔断器状态
    2. 执行调用
    3. 成功 -> 记录成功,返回结果
    4. 失败 -> 记录失败,重试(若还有尝试次数)
    5. 熔断打开 -> 抛出 CircuitOpenError

    Args:
        coro: 返回 awaitable 的可调用对象(每次重试调用一次).
        config: 重试配置.
        circuit_breaker: 熔断器实例.

    Returns:
        T: coro 的最终返回值.

    Raises:
        CircuitOpenError: 熔断打开,请求被拒绝.
        RuntimeError: 重试循环未捕获到任何异常时 (防御性).
    """
    cfg = config or RetryConfig()

    for attempt in range(cfg.max_attempts):
        # 熔断检查
        if circuit_breaker and not await circuit_breaker.can_proceed():
            breaker_name = circuit_breaker.name
            msg = f"Circuit breaker '{breaker_name}' is OPEN"
            raise CircuitOpenError(msg)

        try:
            result = await coro()
        except CircuitOpenError:
            # 熔断打开,直接上抛
            raise
        except Exception as e:
            # retrier 设计上需要 catch 所有非 CircuitOpenError 的异常;
            # 记录失败后, 若还有剩余次数则继续尝试, 否则原样抛出最后一次异常.
            logger.exception(
                "[Retry] attempt %d/%d failed: %s",
                attempt + 1,
                cfg.max_attempts,
                type(e).__name__,
            )
            if circuit_breaker:
                await circuit_breaker.record_failure()

            # 最后一次尝试: 原样抛出最后一次异常, 保持类型可被调用方处理.
            if attempt >= cfg.max_attempts - 1:
                _raise_original(e)

            delay = cfg.calculate_delay(attempt)
            await asyncio.sleep(delay)
        else:
            if circuit_breaker:
                await circuit_breaker.record_success()
            return result

    # 防御性: 仅在 max_attempts<=0 或所有尝试均未失败时进入
    msg = "retry loop exited without capturing an error"  # pragma: no cover - 防御性逻辑
    raise RuntimeError(msg)


def _raise_original(exc: Exception) -> Never:
    raise exc


CircuitBreaker = _CircuitBreaker


__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitOpenError",
    "CircuitState",
    "RetryConfig",
    "with_retry",
]
