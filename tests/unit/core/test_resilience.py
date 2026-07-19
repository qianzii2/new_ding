"""Resilience 模块单元测试:重试 + 熔断器"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitOpenError,
    CircuitState,
    RetryConfig,
    with_retry,
)


# ============================================================
# CircuitBreaker 测试
# ============================================================

class TestCircuitBreaker:
    @pytest.mark.asyncio
    async def test_initial_state_is_closed(self) -> None:
        cb = CircuitBreaker(name="test")
        assert cb.state == CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_can_proceed_when_closed(self) -> None:
        cb = CircuitBreaker(name="test")
        assert await cb.can_proceed() is True

    @pytest.mark.asyncio
    async def test_opens_after_failure_threshold(self) -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=3),
            name="test",
        )
        for _ in range(3):
            await cb.record_failure()

        assert cb.state == CircuitState.OPEN
        assert await cb.can_proceed() is False

    @pytest.mark.asyncio
    async def test_half_open_after_recovery_timeout(self) -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=2,
                recovery_timeout=0.1,  # 100ms
            ),
            name="test",
        )
        # 触发熔断
        await cb.record_failure()
        await cb.record_failure()
        assert cb.state == CircuitState.OPEN

        # 等待 recovery_timeout
        await asyncio.sleep(0.15)
        assert await cb.can_proceed() is True
        assert cb.state == CircuitState.HALF_OPEN

    @pytest.mark.asyncio
    async def test_recovers_after_success_threshold(self) -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=2,
                success_threshold=2,
                recovery_timeout=0.05,
            ),
            name="test",
        )
        # 触发熔断
        await cb.record_failure()
        await cb.record_failure()
        assert cb.state == CircuitState.OPEN

        # 进入半开
        await asyncio.sleep(0.1)
        await cb.can_proceed()
        assert cb.state == CircuitState.HALF_OPEN

        # 成功恢复
        await cb.record_success()
        await cb.record_success()
        assert cb.state == CircuitState.CLOSED

    @pytest.mark.asyncio
    async def test_half_open_failure_returns_to_open(self) -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=2,
                recovery_timeout=0.05,
            ),
            name="test",
        )
        # 触发熔断
        await cb.record_failure()
        await cb.record_failure()

        # 进入半开
        await asyncio.sleep(0.1)
        await cb.can_proceed()
        assert cb.state == CircuitState.HALF_OPEN

        # 半开状态失败
        await cb.record_failure()
        assert cb.state == CircuitState.OPEN

    @pytest.mark.asyncio
    async def test_success_reduces_failure_count(self) -> None:
        cb = CircuitBreaker(name="test")
        await cb.record_failure()
        await cb.record_failure()
        assert cb._failure_count == 2

        await cb.record_success()
        assert cb._failure_count == 1

    @pytest.mark.asyncio
    async def test_get_stats(self) -> None:
        cb = CircuitBreaker(name="my-breaker")
        stats = cb.get_stats()
        assert stats["name"] == "my-breaker"
        assert stats["state"] == "CLOSED"


# ============================================================
# RetryConfig 测试
# ============================================================

class TestRetryConfig:
    def test_calculate_delay_with_backoff(self) -> None:
        config = RetryConfig(
            base_delay=1.0,
            backoff_factor=2.0,
            jitter=0.0,  # 禁用 jitter 以便测试
        )
        # attempt 0: 1.0 * 2^0 = 1.0
        assert config.calculate_delay(0) == pytest.approx(1.0, abs=0.01)
        # attempt 1: 1.0 * 2^1 = 2.0
        assert config.calculate_delay(1) == pytest.approx(2.0, abs=0.01)
        # attempt 2: 1.0 * 2^2 = 4.0
        assert config.calculate_delay(2) == pytest.approx(4.0, abs=0.01)

    def test_calculate_delay_caps_at_max_delay(self) -> None:
        config = RetryConfig(
            base_delay=10.0,
            backoff_factor=2.0,
            max_delay=30.0,
            jitter=0.0,
        )
        # attempt 3: 10 * 2^3 = 80 > max_delay(30)
        assert config.calculate_delay(3) == 30.0

    def test_calculate_delay_has_jitter(self) -> None:
        config = RetryConfig(
            base_delay=1.0,
            jitter=0.5,  # ±50%
        )
        delays = [config.calculate_delay(0) for _ in range(100)]
        # 基准是 1.0, jitter 范围 [0.5, 1.5]
        assert min(delays) >= 0.5
        assert max(delays) <= 1.5


# ============================================================
# with_retry 测试
# ============================================================

class TestWithRetry:
    @pytest.mark.asyncio
    async def test_succeeds_on_first_attempt(self) -> None:
        call_count = 0

        async def succeed():
            nonlocal call_count
            call_count += 1
            return "ok"

        result = await with_retry(succeed)
        assert result == "ok"
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_retries_on_failure(self) -> None:
        call_count = 0

        async def flaky():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("temporary error")
            return "ok"

        result = await with_retry(
            flaky,
            config=RetryConfig(max_attempts=3),
        )
        assert result == "ok"
        assert call_count == 3

    @pytest.mark.asyncio
    async def test_raises_after_max_attempts(self) -> None:
        call_count = 0

        async def always_fail():
            nonlocal call_count
            call_count += 1
            raise ValueError("permanent error")

        with pytest.raises(ValueError):
            await with_retry(
                always_fail,
                config=RetryConfig(max_attempts=3),
            )
        assert call_count == 3

    @pytest.mark.asyncio
    async def test_raises_circuit_open_error(self) -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=1),
            name="test",
        )
        await cb.record_failure()  # 触发熔断

        async def call():
            return "should not reach"

        with pytest.raises(CircuitOpenError):
            await with_retry(call, circuit_breaker=cb)

    @pytest.mark.asyncio
    async def test_records_success_on_circuit_breaker(self) -> None:
        cb = CircuitBreaker(name="test")

        async def succeed():
            return "ok"

        await with_retry(succeed, circuit_breaker=cb)
        assert cb._failure_count == 0

    @pytest.mark.asyncio
    async def test_records_failure_on_circuit_breaker(self) -> None:
        cb = CircuitBreaker(name="test")

        async def fail():
            raise ValueError("error")

        try:
            await with_retry(
                fail,
                config=RetryConfig(max_attempts=1),
                circuit_breaker=cb,
            )
        except ValueError:
            pass

        assert cb._failure_count == 1

    @pytest.mark.asyncio
    async def test_circuit_breaker_prevents_retry(self) -> None:
        call_count = 0
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=1),
            name="test",
        )

        async def fail_then_succeed():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ValueError("first fail")
            return "ok"

        # 第一次失败后熔断打开，后续调用直接拒绝
        with pytest.raises(CircuitOpenError):
            await with_retry(
                fail_then_succeed,
                config=RetryConfig(max_attempts=3),
                circuit_breaker=cb,
            )

        # 只调用了一次（第一次），熔断打开后不再重试
        assert call_count == 1
        assert cb.state == CircuitState.OPEN


# ============================================================
# 集成测试
# ============================================================

class TestResilienceIntegration:
    @pytest.mark.asyncio
    async def test_retry_then_circuit_breaker(self) -> None:
        """测试重试后熔断打开的场景"""
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=3,
                recovery_timeout=0.05,
            ),
            name="test",
        )

        call_count = 0

        async def flaky_once():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise ConnectionError("transient")
            return "ok"

        # 第一次调用：重试后成功
        result = await with_retry(
            flaky_once,
            config=RetryConfig(max_attempts=3),
            circuit_breaker=cb,
        )
        assert result == "ok"
        assert call_count == 2  # 重试一次后成功

    @pytest.mark.asyncio
    async def test_circuit_breaker_half_open_recovery(self) -> None:
        """测试熔断器从半开到恢复"""
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=1,
                success_threshold=2,
                recovery_timeout=0.05,
            ),
            name="test",
        )

        # 触发熔断
        await cb.record_failure()
        assert cb.state == CircuitState.OPEN

        # 等待 recovery_timeout
        await asyncio.sleep(0.1)

        # 进入半开
        assert await cb.can_proceed() is True
        assert cb.state == CircuitState.HALF_OPEN

        # 两次成功后恢复
        await cb.record_success()
        assert cb.state == CircuitState.HALF_OPEN
        await cb.record_success()
        assert cb.state == CircuitState.CLOSED


__all__ = [
    "TestCircuitBreaker",
    "TestRetryConfig",
    "TestWithRetry",
    "TestResilienceIntegration",
]
