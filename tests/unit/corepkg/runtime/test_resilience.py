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
    NonRetryableError,
    RetryConfig,
    with_retry,
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_ge,
    expect_le,
    expect_true,
)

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


# ============================================================
# P0-7: RetryConfig.calculate_delay jitter 永不突破 max_delay
# ============================================================
#
# 历史 bug: ``delay = min(base * backoff**n, max_delay) + jitter_uniform(-r, +r)``
# 把 jitter 加在 clamp 之后, 几乎必然突破 max_delay.
# 修复: 先加 jitter 再 clamp 到 max_delay, 同时 clamp 非负.
#
# 用法上的取舍: 计算 base = max_delay, jitter=0.5 (即 [-0.5*max, +0.5*max])
# 配合 200 次随机抽样, P(超界) ~= 50%. 用 mock random 让测试确定性可复现,
# 避免 flaky.


class _TestP0RetryDelayBound:
    """P0-7: jitter 必须 clamp 到 max_delay."""

    @staticmethod
    def test_delay_never_exceeds_max_delay_with_deterministic_jitter() -> None:
        """用 mock 替换模块级 _RANDOM, 让确定性采样到超界值, 证明 clamp 生效.

        历史 bug 链路:
            delay = min(base * backoff**n, max_delay) + jitter
            base=10, max=10, attempt=1 -> delay = 10 + uniform(-5, +5) ∈ [5, 15]
            若修复缺位 (jitter 加在 clamp 之后), delay 可达 15 > max=10.

        修复: clamp 在 jitter 之后, 永远 ∈ [0, max_delay].
        """
        from unittest.mock import patch

        from corepkg.runtime import resilience as _resil

        cfg = RetryConfig(
            base_delay=10.0, max_delay=10.0, backoff_factor=2.0, jitter=0.5
        )

        # 让 _RANDOM.uniform 总是返回 5.0 (即最大正向 jitter).
        # delay = base(10) + 5 = 15 → 修复后必须 clamp 到 10.
        with patch.object(_resil._RANDOM, "uniform", return_value=5.0):
            delay = cfg.calculate_delay(attempt=1)
            expect_le(
                delay,
                cfg.max_delay,
                f"delay={delay} 必须 <= max_delay={cfg.max_delay}",
            )

    @staticmethod
    def test_delay_non_negative_with_extreme_negative_jitter() -> None:
        """极端负 jitter 必须 clamp 到 0, 不变负."""
        from unittest.mock import patch

        from corepkg.runtime import resilience as _resil

        cfg = RetryConfig(
            base_delay=5.0, max_delay=30.0, backoff_factor=2.0, jitter=0.9
        )
        with patch.object(_resil._RANDOM, "uniform", return_value=-100.0):
            delay = cfg.calculate_delay(attempt=0)
            expect_ge(
                delay,
                0.0,
                f"delay={delay} 必须 >= 0 (极端负 jitter 应被 clamp 到 0)",
            )


# ============================================================
# P0-10: NonRetryableError 立即 re-raise, 不重试
# ============================================================
#
# 历史 bug: ``with_retry`` 捕获所有 ``Exception`` (含 ``KeyError``, ``TypeError``,
# 业务数据完整性错误), 浪费 backoff 延迟. 现业务方可 raise NonRetryableError
# 显式声明"不应重试", 立即 re-raise 不计入 attempt 计数.


class _TestP0NonRetryable:
    """P0-10: NonRetryableError 必须立即 raise, 不进入重试循环."""

    @pytest.mark.asyncio
    @staticmethod
    async def test_non_retryable_error_not_retried() -> None:
        attempts = 0

        async def coro() -> None:
            nonlocal attempts
            attempts += 1
            raise NonRetryableError("data integrity error")

        with pytest.raises(NonRetryableError):
            await with_retry(
                coro, config=RetryConfig(max_attempts=5, base_delay=0.01)
            )

        expect_equal(
            attempts,
            1,
            "NonRetryableError 必须只尝试 1 次, 不进入 backoff",
        )

    @pytest.mark.asyncio
    @staticmethod
    async def test_normal_exception_still_retried() -> None:
        """非 NonRetryableError 仍按原有重试逻辑, 验证未误伤."""
        attempts = 0

        async def coro() -> str:
            nonlocal attempts
            attempts += 1
            if attempts < 3:
                raise OSError("transient")
            return "ok"

        result = await with_retry(
            coro, config=RetryConfig(max_attempts=5, base_delay=0.001)
        )
        expect_equal(attempts, 3, "OSError 应被重试至第 3 次成功")
        expect_equal(result, "ok", "最终结果应正确")


TestP0RetryDelayBound = _TestP0RetryDelayBound
TestP0NonRetryable = _TestP0NonRetryable
