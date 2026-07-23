# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Resilience 模块单元测试:重试 + 熔断器."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Never

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitOpenError,
    CircuitState,
    RetryConfig,
    with_retry,
)
from tests.unit.corepkg.asserts import expect_equal, expect_false, expect_true

# ============================================================
# CircuitBreaker 测试
# ============================================================


class _TestCircuitBreaker:
    @pytest.mark.asyncio
    @staticmethod
    async def test_initial_state_is_closed() -> None:
        cb = CircuitBreaker(name="test")
        expect_equal(cb.state, CircuitState.CLOSED, "cb.state == CircuitState.CLOSED")

    @pytest.mark.asyncio
    @staticmethod
    async def test_can_proceed_when_closed() -> None:
        cb = CircuitBreaker(name="test")
        expect_true(await cb.can_proceed(), "熔断器应允许请求通过")

    @pytest.mark.asyncio
    @staticmethod
    async def test_opens_after_failure_threshold() -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=3),
            name="test",
        )
        for _ in range(3):
            await cb.record_failure()

        expect_equal(cb.state, CircuitState.OPEN, "cb.state == CircuitState.OPEN")
        expect_false(await cb.can_proceed(), "打开的熔断器应拒绝请求")

    @pytest.mark.asyncio
    @staticmethod
    async def test_half_open_after_recovery_timeout() -> None:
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
        expect_equal(cb.state, CircuitState.OPEN, "cb.state == CircuitState.OPEN")

        # 等待 recovery_timeout
        await asyncio.sleep(0.15)
        expect_true(await cb.can_proceed(), "熔断器应允许请求通过")
        expect_equal(cb.state, CircuitState.HALF_OPEN, "cb.state == CircuitState.HALF_OPEN")

    @pytest.mark.asyncio
    @staticmethod
    async def test_recovers_after_success_threshold() -> None:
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
        expect_equal(cb.state, CircuitState.OPEN, "cb.state == CircuitState.OPEN")

        # 进入半开
        await asyncio.sleep(0.1)
        await cb.can_proceed()
        expect_equal(cb.state, CircuitState.HALF_OPEN, "cb.state == CircuitState.HALF_OPEN")

        # 成功恢复
        await cb.record_success()
        await cb.record_success()
        expect_equal(cb.state, CircuitState.CLOSED, "cb.state == CircuitState.CLOSED")

    @pytest.mark.asyncio
    @staticmethod
    async def test_half_open_failure_returns_to_open() -> None:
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
        expect_equal(cb.state, CircuitState.HALF_OPEN, "cb.state == CircuitState.HALF_OPEN")

        # 半开状态失败
        await cb.record_failure()
        expect_equal(cb.state, CircuitState.OPEN, "cb.state == CircuitState.OPEN")

    @pytest.mark.asyncio
    @staticmethod
    async def test_success_reduces_failure_count() -> None:
        cb = CircuitBreaker(name="test")
        await cb.record_failure()
        await cb.record_failure()
        expect_equal(vars(cb)["_failure_count"], 2, "失败计数应为二")

        await cb.record_success()
        expect_equal(vars(cb)["_failure_count"], 1, "失败计数应为一")

    @pytest.mark.asyncio
    @staticmethod
    async def test_get_stats() -> None:
        cb = CircuitBreaker(name="my-breaker")
        stats = cb.get_stats()
        expect_equal(stats["name"], "my-breaker", 'stats["name"] == "my-breaker"')
        expect_equal(stats["state"], "CLOSED", 'stats["state"] == "CLOSED"')


# ============================================================
# RetryConfig 测试
# ============================================================


class _TestRetryConfig:
    @staticmethod
    def test_calculate_delay_with_backoff() -> None:
        config = RetryConfig(
            base_delay=1.0,
            backoff_factor=2.0,
            jitter=0.0,  # 禁用 jitter 以便测试
        )
        # attempt 0: 1.0 * 2^0 = 1.0
        expect_equal(
            config.calculate_delay(0),
            pytest.approx(1.0, abs=0.01),
            "config.calculate_delay(0) == pytest.approx(1.0, abs=0.01)",
        )
        # attempt 1: 1.0 * 2^1 = 2.0
        expect_equal(
            config.calculate_delay(1),
            pytest.approx(2.0, abs=0.01),
            "config.calculate_delay(1) == pytest.approx(2.0, abs=0.01)",
        )
        # attempt 2: 1.0 * 2^2 = 4.0
        expect_equal(
            config.calculate_delay(2),
            pytest.approx(4.0, abs=0.01),
            "config.calculate_delay(2) == pytest.approx(4.0, abs=0.01)",
        )

    @staticmethod
    def test_calculate_delay_caps_at_max_delay() -> None:
        config = RetryConfig(
            base_delay=10.0,
            backoff_factor=2.0,
            max_delay=30.0,
            jitter=0.0,
        )
        # attempt 3: 10 * 2^3 = 80 > max_delay(30)
        expect_equal(config.calculate_delay(3), 30.0, "config.calculate_delay(3) == 30.0")

    @staticmethod
    def test_calculate_delay_has_jitter() -> None:
        config = RetryConfig(
            base_delay=1.0,
            jitter=0.5,  # ±50%
        )
        delays = [config.calculate_delay(0) for _ in range(100)]
        # 基准是 1.0, jitter 范围 [0.5, 1.5]
        min_delay = 0.5
        max_delay = 1.5
        expect_true(min(delays) >= min_delay, "抖动延迟不应低于下限")
        expect_true(max(delays) <= max_delay, "抖动延迟不应高于上限")


# ============================================================
# with_retry 测试
# ============================================================


class _TestWithRetry:
    @pytest.mark.asyncio
    @staticmethod
    async def test_succeeds_on_first_attempt() -> None:
        call_count = 0

        async def succeed() -> str:
            nonlocal call_count
            await asyncio.sleep(0)
            call_count += 1
            return "ok"

        result = await with_retry(succeed)
        expect_equal(result, "ok", 'result == "ok"')
        expect_equal(call_count, 1, "call_count == 1")

    @pytest.mark.asyncio
    @staticmethod
    async def test_retries_on_failure() -> None:
        call_count = 0
        success_attempt = 3

        async def flaky() -> str:
            nonlocal call_count
            await asyncio.sleep(0)
            call_count += 1
            if call_count < success_attempt:
                msg = "temporary error"
                raise ValueError(msg)
            return "ok"

        result = await with_retry(
            flaky,
            config=RetryConfig(max_attempts=success_attempt),
        )
        expect_equal(result, "ok", 'result == "ok"')
        expect_equal(call_count, success_attempt, "应在第三次调用成功")

    @pytest.mark.asyncio
    @staticmethod
    async def test_raises_after_max_attempts() -> None:
        call_count = 0

        async def always_fail() -> Never:
            nonlocal call_count
            await asyncio.sleep(0)
            call_count += 1
            msg = "permanent error"
            raise ValueError(msg)

        with pytest.raises(ValueError, match="permanent error"):
            await with_retry(
                always_fail,
                config=RetryConfig(max_attempts=3),
            )
        expect_equal(call_count, 3, "call_count == 3")

    @pytest.mark.asyncio
    @staticmethod
    async def test_raises_circuit_open_error() -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=1),
            name="test",
        )
        await cb.record_failure()  # 触发熔断

        async def call() -> str:
            await asyncio.sleep(0)
            return "should not reach"

        with pytest.raises(CircuitOpenError):
            await with_retry(call, circuit_breaker=cb)

    @pytest.mark.asyncio
    @staticmethod
    async def test_records_success_on_circuit_breaker() -> None:
        cb = CircuitBreaker(name="test")

        async def succeed() -> str:
            await asyncio.sleep(0)
            return "ok"

        await with_retry(succeed, circuit_breaker=cb)
        expect_equal(vars(cb)["_failure_count"], 0, "失败计数应清零")

    @pytest.mark.asyncio
    @staticmethod
    async def test_records_failure_on_circuit_breaker() -> None:
        cb = CircuitBreaker(name="test")

        async def fail() -> Never:
            await asyncio.sleep(0)
            msg = "error"
            raise ValueError(msg)

        with contextlib.suppress(ValueError):
            await with_retry(
                fail,
                config=RetryConfig(max_attempts=1),
                circuit_breaker=cb,
            )

        expect_equal(vars(cb)["_failure_count"], 1, "失败计数应为一")

    @pytest.mark.asyncio
    @staticmethod
    async def test_circuit_breaker_prevents_retry() -> None:
        call_count = 0
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=1),
            name="test",
        )

        async def fail_then_succeed() -> str:
            nonlocal call_count
            await asyncio.sleep(0)
            call_count += 1
            if call_count == 1:
                msg = "first fail"
                raise ValueError(msg)
            return "ok"

        # 第一次失败后熔断打开,后续调用直接拒绝
        with pytest.raises(CircuitOpenError):
            await with_retry(
                fail_then_succeed,
                config=RetryConfig(max_attempts=3),
                circuit_breaker=cb,
            )

        # 熔断打开后不应继续调用。
        expect_equal(call_count, 1, "call_count == 1")
        expect_equal(cb.state, CircuitState.OPEN, "cb.state == CircuitState.OPEN")


# ============================================================
# 集成测试
# ============================================================


class _TestResilienceIntegration:
    @pytest.mark.asyncio
    @staticmethod
    async def test_retry_then_circuit_breaker() -> None:
        """测试重试后熔断打开的场景."""
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=3,
                recovery_timeout=0.05,
            ),
            name="test",
        )

        call_count = 0

        async def flaky_once() -> str:
            nonlocal call_count
            await asyncio.sleep(0)
            call_count += 1
            if call_count == 1:
                msg = "transient"
                raise ConnectionError(msg)
            return "ok"

        # 首次失败后重试成功。
        result = await with_retry(
            flaky_once,
            config=RetryConfig(max_attempts=3),
            circuit_breaker=cb,
        )
        expect_equal(result, "ok", 'result == "ok"')
        expected_calls = 2
        expect_equal(call_count, expected_calls, "失败一次后应在第二次调用成功")

    @pytest.mark.asyncio
    @staticmethod
    async def test_circuit_breaker_half_open_recovery() -> None:
        """测试熔断器从半开到恢复."""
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
        expect_equal(cb.state, CircuitState.OPEN, "cb.state == CircuitState.OPEN")

        # 等待 recovery_timeout
        await asyncio.sleep(0.1)

        # 进入半开
        expect_true(await cb.can_proceed(), "熔断器应允许请求通过")
        expect_equal(cb.state, CircuitState.HALF_OPEN, "cb.state == CircuitState.HALF_OPEN")

        # 两次成功后恢复
        await cb.record_success()
        expect_equal(cb.state, CircuitState.HALF_OPEN, "cb.state == CircuitState.HALF_OPEN")
        await cb.record_success()
        expect_equal(cb.state, CircuitState.CLOSED, "cb.state == CircuitState.CLOSED")


TestCircuitBreaker = _TestCircuitBreaker
TestResilienceIntegration = _TestResilienceIntegration
TestRetryConfig = _TestRetryConfig
TestWithRetry = _TestWithRetry


__all__ = [
    "TestCircuitBreaker",
    "TestResilienceIntegration",
    "TestRetryConfig",
    "TestWithRetry",
]
