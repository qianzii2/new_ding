"""轻量级重试 + 熔断器，无外部依赖。

Usage:
    from corepkg.runtime.resilience import (
        CircuitBreaker, RetryConfig, CircuitBreakerConfig,
        with_retry, CircuitOpenError,
    )

    # 熔断器（按 peer 独立）
    dingtalk_breaker = CircuitBreaker(name="dingtalk")

    # 调用
    try:
        result = await with_retry(
            lambda: peer.send_text(...),
            config=RetryConfig(max_attempts=3),
            circuit_breaker=dingtalk_breaker,
        )
    except CircuitOpenError:
        logger.warning("熔断打开，拒绝请求")
"""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable, TypeVar, Awaitable

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)
T = TypeVar('T')


class CircuitState(Enum):
    """熔断器状态机"""
    CLOSED = auto()    # 正常，请求通过
    OPEN = auto()      # 熔断，快速失败
    HALF_OPEN = auto() # 半开，允许探测


@dataclass
class RetryConfig:
    """重试配置"""
    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0
    backoff_factor: float = 2.0
    jitter: float = 0.3  # ±15% 随机抖动

    def calculate_delay(self, attempt: int) -> float:
        """计算退避延迟"""
        delay = min(
            self.base_delay * (self.backoff_factor ** attempt),
            self.max_delay,
        )
        # 添加 jitter
        jitter_range = delay * self.jitter
        return delay + random.uniform(-jitter_range, jitter_range)


@dataclass
class CircuitBreakerConfig:
    """熔断器配置"""
    failure_threshold: int = 5        # 连续失败 N 次后熔断
    success_threshold: int = 2       # 半开状态下成功 N 次后恢复
    recovery_timeout: float = 30.0   # 熔断后多久进入半开


class CircuitOpenError(Exception):
    """熔断打开时抛出的异常"""
    pass


class CircuitBreaker:
    """熔断器：CLOSED → OPEN → HALF_OPEN 状态流转

    状态说明:
    - CLOSED: 正常状态，请求通过，失败累积
    - OPEN: 熔断状态，快速失败，不调用下游
    - HALF_OPEN: 半开状态，允许探测请求
    """

    def __init__(
        self,
        config: CircuitBreakerConfig | None = None,
        name: str = "default",
    ):
        self._config = config or CircuitBreakerConfig()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = 0.0
        self._lock = asyncio.Lock()
        self._name = name

    @property
    def state(self) -> CircuitState:
        return self._state

    @property
    def name(self) -> str:
        return self._name

    async def can_proceed(self) -> bool:
        """检查是否可以继续执行请求"""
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
                        "[CircuitBreaker] %s: OPEN → HALF_OPEN (elapsed=%.1fs)",
                        self._name, elapsed,
                    )
                    return True
                return False

            # HALF_OPEN: 允许请求通过进行探测
            return True

    async def record_success(self) -> None:
        """记录成功"""
        async with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self._config.success_threshold:
                    self._state = CircuitState.CLOSED
                    self._failure_count = 0
                    self._success_count = 0
                    logger.info("[CircuitBreaker] %s: HALF_OPEN → CLOSED (recovered)", self._name)
            elif self._state == CircuitState.CLOSED:
                # 成功时逐步降低失败计数（避免误判）
                self._failure_count = max(0, self._failure_count - 1)

    async def record_failure(self) -> None:
        """记录失败"""
        async with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.monotonic()

            if self._state == CircuitState.HALF_OPEN:
                # 半开状态失败，回到熔断
                self._state = CircuitState.OPEN
                logger.warning(
                    "[CircuitBreaker] %s: HALF_OPEN → OPEN (probe failed, successes=%d)",
                    self._name, self._success_count,
                )
            elif self._failure_count >= self._config.failure_threshold:
                self._state = CircuitState.OPEN
                logger.warning(
                    "[CircuitBreaker] %s: CLOSED → OPEN (failures=%d >= threshold=%d)",
                    self._name, self._failure_count, self._config.failure_threshold,
                )

    def get_stats(self) -> dict:
        """获取熔断器状态（用于监控）"""
        return {
            "name": self._name,
            "state": self._state.name,
            "failure_count": self._failure_count,
            "success_count": self._success_count,
        }


async def with_retry(
    coro: Callable[[], Awaitable[T]],
    config: RetryConfig | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> T:
    """带重试和熔断的调用包装器

    流程:
    1. 检查熔断器状态
    2. 执行调用
    3. 成功 → 记录成功，返回结果
    4. 失败 → 记录失败，重试（若还有尝试次数）
    5. 熔断打开 → 抛出 CircuitOpenError
    """
    cfg = config or RetryConfig()
    last_error: Exception | None = None

    for attempt in range(cfg.max_attempts):
        # 熔断检查
        if circuit_breaker:
            if not await circuit_breaker.can_proceed():
                raise CircuitOpenError(
                    f"Circuit breaker '{circuit_breaker.name}' is OPEN"
                )

        try:
            result = await coro()
            if circuit_breaker:
                await circuit_breaker.record_success()
            return result

        except CircuitOpenError:
            # 熔断打开，直接上抛
            raise

        except Exception as e:
            last_error = e
            if circuit_breaker:
                await circuit_breaker.record_failure()

            # 最后一次尝试
            if attempt >= cfg.max_attempts - 1:
                break

            delay = cfg.calculate_delay(attempt)
            logger.warning(
                "[Retry] attempt %d/%d failed: %s, retrying in %.2fs",
                attempt + 1, cfg.max_attempts, type(e).__name__, delay,
            )
            await asyncio.sleep(delay)

    raise last_error


__all__ = [
    "CircuitState",
    "RetryConfig",
    "CircuitBreakerConfig",
    "CircuitBreaker",
    "CircuitOpenError",
    "with_retry",
]
