# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Resilience 模块单元测试: 重试 + 熔断器.

本测试使用 Rust CircuitBreaker API，直接调用 await get_state() 获取状态。
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitOpenError,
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
        state = await cb.get_state()
        expect_equal(state.state, "CLOSED", "cb.state == CLOSED")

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

        state = await cb.get_state()
        expect_equal(state.state, "OPEN", "cb.state == open")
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
        state1 = await cb.get_state()
        expect_equal(state1.state, "OPEN", "cb.state == open")

        # 等待 recovery_timeout
        await asyncio.sleep(0.15)
        expect_true(await cb.can_proceed(), "熔断器应允许请求通过")
        state2 = await cb.get_state()
        expect_equal(state2.state, "HALF_OPEN", "cb.state == half_open")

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
        state1 = await cb.get_state()
        expect_equal(state1.state, "OPEN", "cb.state == open")

        # 等待 recovery_timeout
        await asyncio.sleep(0.1)
        await cb.can_proceed()

        # 半开状态
        state2 = await cb.get_state()
        expect_equal(state2.state, "HALF_OPEN", "cb.state == half_open")

        # 两次成功后恢复
        await cb.record_success()
        await cb.record_success()
        state3 = await cb.get_state()
        expect_equal(state3.state, "CLOSED", "cb.state == closed")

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
        state1 = await cb.get_state()
        expect_equal(state1.state, "OPEN", "cb.state == open")

        # 等待 recovery_timeout
        await asyncio.sleep(0.1)
        await cb.can_proceed()

        # 半开状态
        state2 = await cb.get_state()
        expect_equal(state2.state, "HALF_OPEN", "cb.state == half_open")

        # 半开状态失败
        await cb.record_failure()
        state3 = await cb.get_state()
        expect_equal(state3.state, "OPEN", "cb.state == open")

    @pytest.mark.asyncio
    @staticmethod
    async def test_failure_count_increments() -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=10),
            name="test",
        )
        await cb.record_failure()
        await cb.record_failure()
        state = await cb.get_state()
        expect_equal(state.failure_count, 2, "failure_count == 2")

    @pytest.mark.asyncio
    @staticmethod
    async def test_reset_clears_state() -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=2),
            name="test",
        )
        await cb.record_failure()
        await cb.record_failure()
        state1 = await cb.get_state()
        expect_equal(state1.state, "OPEN", "cb.state == open")

        await cb.reset()
        state2 = await cb.get_state()
        expect_equal(state2.state, "CLOSED", "cb.state == closed")


# ============================================================
# 重试测试
# ============================================================


class _TestWithRetry:
    @pytest.mark.asyncio
    @staticmethod
    async def test_succeeds_on_first_attempt() -> None:
        call_count = 0

        async def succeed() -> str:
            await asyncio.sleep(0)
            nonlocal call_count
            call_count += 1
            return "ok"

        result = await with_retry(succeed, RetryConfig(max_attempts=3))
        expect_equal(result, "ok", "result == ok")
        expect_equal(call_count, 1, "call_count == 1")

    @pytest.mark.asyncio
    @staticmethod
    async def test_retries_on_failure() -> None:
        call_count = 0

        async def fail_twice() -> str:
            await asyncio.sleep(0)
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("fail")
            return "ok"

        result = await with_retry(
            fail_twice,
            RetryConfig(max_attempts=3, base_delay=0.01),
        )
        expect_equal(result, "ok", "result == ok")
        expect_equal(call_count, 3, "call_count == 3")

    @pytest.mark.asyncio
    @staticmethod
    async def test_raises_after_max_attempts() -> None:
        call_count = 0

        async def always_fail() -> str:
            await asyncio.sleep(0)
            nonlocal call_count
            call_count += 1
            raise ValueError("always fail")

        error: Exception | None = None
        try:
            await with_retry(
                always_fail,
                RetryConfig(max_attempts=2, base_delay=0.01),
            )
        except Exception as e:
            error = e
        expect_true(error is not None, "应抛出异常")
        expect_true(isinstance(error, ValueError), "应为 ValueError")

        expect_equal(call_count, 2, "call_count == 2")

    @pytest.mark.asyncio
    @staticmethod
    async def test_raises_circuit_open_error() -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=1),
            name="test",
        )
        await cb.record_failure()

        error: Exception | None = None
        try:
            await with_retry(lambda: asyncio.sleep(0), circuit_breaker=cb)
        except Exception as e:
            error = e
        expect_true(error is not None, "应抛出 CircuitOpenError")
        expect_true(isinstance(error, CircuitOpenError), "应为 CircuitOpenError")


# ============================================================
# 集成测试
# ============================================================


class _TestResilienceIntegration:
    @pytest.mark.asyncio
    @staticmethod
    async def test_retry_then_circuit_breaker() -> None:
        call_count = 0

        async def flaky() -> str:
            await asyncio.sleep(0)
            nonlocal call_count
            call_count += 1
            raise ValueError("flaky")

        cb = CircuitBreaker(
            config=CircuitBreakerConfig(failure_threshold=1),
            name="test",
        )

        error: Exception | None = None
        try:
            await with_retry(
                flaky,
                RetryConfig(max_attempts=2, base_delay=0.01),
                circuit_breaker=cb,
            )
        except Exception as e:
            error = e

        expect_true(error is not None, "应抛出异常")
        expect_true(isinstance(error, CircuitOpenError), "应为 CircuitOpenError")

        # 重试被熔断器阻止
        expect_equal(call_count, 1, "熔断打开后不再重试")

    @pytest.mark.asyncio
    @staticmethod
    async def test_circuit_breaker_half_open_recovery() -> None:
        cb = CircuitBreaker(
            config=CircuitBreakerConfig(
                failure_threshold=2,
                success_threshold=1,
                recovery_timeout=0.05,
            ),
            name="test",
        )

        # 触发熔断
        await cb.record_failure()
        await cb.record_failure()
        state1 = await cb.get_state()
        expect_equal(state1.state, "OPEN", "cb.state == open")

        # 等待恢复
        await asyncio.sleep(0.1)
        await cb.can_proceed()
        state2 = await cb.get_state()
        expect_equal(state2.state, "HALF_OPEN", "cb.state == half_open")

        # 成功恢复
        await cb.record_success()
        state3 = await cb.get_state()
        expect_equal(state3.state, "CLOSED", "cb.state == closed")


TestCircuitBreaker = _TestCircuitBreaker
TestWithRetry = _TestWithRetry
TestResilienceIntegration = _TestResilienceIntegration
