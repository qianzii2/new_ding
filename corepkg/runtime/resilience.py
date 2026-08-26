# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""熔断器与重试 - 纯 Python 实现."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import asyncio

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

_RANDOM = random.SystemRandom()


class _CircuitState:
    """熔断器状态对象."""
    __slots__ = ("state",)

    def __init__(self, state: str) -> None:
        self.state = state


class CircuitBreaker:
    """纯 Python 熔断器实现.

    - CLOSED: 正常, 允许请求
    - OPEN: 熔断, 拒绝请求
    - HALF_OPEN: 半开, 允许探测请求
    """

    __slots__ = ("_name", "_failure_threshold", "_success_threshold", "_recovery_timeout",
                 "_half_open_limit", "_failure_count", "_success_count", "_state",
                 "_last_failure_time", "_half_open_probes", "_lock")

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
        half_open_limit: int = 5,
    ) -> None:
        if failure_threshold <= 0:
            raise ValueError(f"failure_threshold must be > 0, got {failure_threshold}")
        if success_threshold <= 0:
            raise ValueError(f"success_threshold must be > 0, got {success_threshold}")
        if not name:
            raise ValueError("name must be non-empty")

        self._name = name
        self._failure_threshold = failure_threshold
        self._success_threshold = success_threshold
        self._recovery_timeout = recovery_timeout_secs
        self._half_open_limit = half_open_limit
        self._failure_count = 0
        self._success_count = 0
        self._state = "CLOSED"
        self._last_failure_time = 0.0
        self._half_open_probes = 0
        self._lock = asyncio.Lock()

    @property
    def name(self) -> str:
        return self._name

    async def can_proceed(self) -> bool:
        """检查是否可以继续执行请求."""
        async with self._lock:
            if self._state == "OPEN":
                if time.time() - self._last_failure_time >= self._recovery_timeout:
                    self._state = "HALF_OPEN"
                    self._half_open_probes = 0
            # HALF_OPEN: 允许有限探测请求
            if self._state == "HALF_OPEN":
                if self._half_open_probes < self._half_open_limit:
                    self._half_open_probes += 1
                    return True
                return False
            return self._state == "CLOSED"

    async def record_success(self) -> None:
        """记录成功."""
        async with self._lock:
            if self._state == "HALF_OPEN":
                self._success_count += 1
                if self._success_count >= self._success_threshold:
                    self._state = "CLOSED"
                    self._failure_count = 0
                    self._success_count = 0
            elif self._state == "CLOSED":
                self._failure_count = max(0, self._failure_count - 1)

    async def record_failure(self) -> None:
        """记录失败."""
        async with self._lock:
            self._last_failure_time = time.time()
            if self._state == "HALF_OPEN":
                self._state = "OPEN"
                self._success_count = 0
            elif self._state == "CLOSED":
                self._failure_count += 1
                if self._failure_count >= self._failure_threshold:
                    self._state = "OPEN"

    async def get_state(self) -> _CircuitState:
        """获取熔断器状态."""
        async with self._lock:
            return _CircuitState(self._state)

    async def reset(self) -> None:
        """重置熔断器."""
        async with self._lock:
            self._state = "CLOSED"
            self._failure_count = 0
            self._success_count = 0


class CircuitBreakerRegistry:
    """熔断器注册表."""

    __slots__ = ("_config", "_breakers", "_lock")

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        success_threshold: int = 2,
        recovery_timeout_secs: float = 30.0,
    ) -> None:
        self._config = {
            "failure_threshold": failure_threshold,
            "success_threshold": success_threshold,
            "recovery_timeout_secs": recovery_timeout_secs,
        }
        self._breakers: dict[str, CircuitBreaker] = {}
        self._lock = asyncio.Lock()

    async def get_or_create(self, name: str) -> CircuitBreaker:
        """按名称获取或创建熔断器."""
        async with self._lock:
            if name not in self._breakers:
                self._breakers[name] = CircuitBreaker(name=name, **self._config)
            return self._breakers[name]

    async def reset(self, name: str | None = None) -> None:
        """重置单个或全部熔断器."""
        if name is None:
            async with self._lock:
                self._breakers.clear()
            return
        breaker = self._breakers.get(name)
        if breaker is not None:
            await breaker.reset()

    def names(self) -> list[str]:
        return list(self._breakers.keys())

    def __len__(self) -> int:
        return len(self._breakers)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._breakers


class CircuitOpenError(Exception):
    """熔断器打开异常."""

    def __init__(self, message: str = "", breaker_name: str = "") -> None:
        self.message = message
        self.breaker_name = breaker_name
        super().__init__(message)


class NonRetryableError(Exception):
    """不应被 with_retry 重试的异常标记."""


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
        base = self.base_delay * (self.backoff_factor**attempt)
        jitter_range = base * self.jitter
        jittered = base + _RANDOM.uniform(-jitter_range, jitter_range)
        return max(0.0, min(jittered, self.max_delay))


@dataclass
class CircuitBreakerConfig:
    """熔断器配置."""

    failure_threshold: int = 5
    success_threshold: int = 2
    recovery_timeout: float = 30.0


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
        except NonRetryableError:
            raise
        except Exception:
            if circuit_breaker:
                await circuit_breaker.record_failure()
            if attempt >= cfg.max_attempts - 1:
                raise
            delay = cfg.calculate_delay(attempt)
            await asyncio.sleep(delay)
        else:
            if circuit_breaker:
                await circuit_breaker.record_success()
            return result

    msg = "with_retry fell through unexpectedly"
    raise RuntimeError(msg)


__all__ = [
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "RetryConfig",
    "with_retry",
]