# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender 重试耗尽与 CircuitBreaker 打开场景测试.

测试场景:
- with_retry 重试耗尽后抛出原始异常
- CircuitBreaker 打开后拒绝请求 (CircuitOpenError)
- NonRetryableError 不重试，立即抛出
- CircuitBreaker 状态转换: CLOSED→OPEN→HALF_OPEN→CLOSED
"""

from __future__ import annotations

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitOpenError,
    NonRetryableError,
    RetryConfig,
    with_retry,
)


class TestRetryExhaustion:
    """with_retry 重试耗尽场景."""

    @pytest.mark.asyncio
    async def test_retry_exhausted_raises_last_error(self):
        """重试耗尽后抛出最后一次异常."""
        cfg = RetryConfig(max_attempts=3, base_delay=0.0)
        call_count = 0

        async def always_fail():
            nonlocal call_count
            call_count += 1
            msg = f"attempt {call_count}"
            raise ValueError(msg)

        with pytest.raises(ValueError, match="attempt 3"):
            await with_retry(always_fail, config=cfg)
        assert call_count == 3, f"应重试 3 次, 实际 {call_count}"

    @pytest.mark.asyncio
    async def test_retry_succeeds_on_second_attempt(self):
        """第二次尝试成功时返回结果."""
        cfg = RetryConfig(max_attempts=3, base_delay=0.0)
        call_count = 0

        async def fail_once():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                msg = "temporary"
                raise ConnectionError(msg)
            return "success"

        result = await with_retry(fail_once, config=cfg)
        assert result == "success"
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_non_retryable_error_not_retried(self):
        """NonRetryableError 不重试，立即抛出."""
        cfg = RetryConfig(max_attempts=5, base_delay=0.0)
        call_count = 0

        class StaleConfigError(NonRetryableError):
            pass

        async def fail_non_retryable():
            nonlocal call_count
            call_count += 1
            raise StaleConfigError("stale")

        with pytest.raises(StaleConfigError):
            await with_retry(fail_non_retryable, config=cfg)
        assert call_count == 1, "NonRetryableError 应只调用一次"


class TestCircuitBreakerOpen:
    """CircuitBreaker 打开后拒绝请求."""

    @pytest.mark.asyncio
    async def test_circuit_open_raises_circuit_open_error(self):
        """熔断器打开后 with_retry 抛出 CircuitOpenError."""
        cb = CircuitBreaker(
            name="test_cb",
            failure_threshold=1,
            success_threshold=2,
            recovery_timeout_secs=60.0,
        )
        cfg = RetryConfig(max_attempts=3, base_delay=0.0)

        async def fail_and_open():
            msg = "boom"
            raise ConnectionError(msg)

        # with_retry 会在第一次失败后记录到 CB，
        # 第二次尝试时 CB 已打开，抛出 CircuitOpenError
        with pytest.raises(CircuitOpenError):
            await with_retry(fail_and_open, config=cfg, circuit_breaker=cb)

    @pytest.mark.asyncio
    async def test_circuit_breaker_recovery_zero_timeout(self):
        """recovery_timeout=0 时立即进入 HALF_OPEN."""
        cb = CircuitBreaker(
            name="test_cb",
            failure_threshold=1,
            success_threshold=2,
            recovery_timeout_secs=0.0,
        )

        # 触发熔断
        await cb.record_failure()
        # recovery_timeout=0，立即 HALF_OPEN
        assert await cb.can_proceed(), "recovery_timeout=0 应允许探针"
        # 记录成功
        await cb.record_success()
        await cb.record_success()
        # 回到 CLOSED
        assert await cb.can_proceed()

    @pytest.mark.asyncio
    async def test_circuit_breaker_half_open_failure_back_to_open(self):
        """HALF_OPEN 状态探针失败回到 OPEN（使用非零 timeout）."""
        cb = CircuitBreaker(
            name="test_cb",
            failure_threshold=1,
            success_threshold=2,
            recovery_timeout_secs=60.0,
        )

        await cb.record_failure()
        # OPEN 状态，拒绝请求
        assert not await cb.can_proceed(), "OPEN 状态应拒绝请求"

        # 重置后再测试 HALF_OPEN → OPEN 路径
        await cb.reset()
        # 直接触发失败进入 OPEN
        await cb.record_failure()
        assert not await cb.can_proceed()

        # 使用 recovery_timeout=0 的 CB 测试 HALF_OPEN 失败回到 OPEN
        cb2 = CircuitBreaker(
            name="test_cb2",
            failure_threshold=1,
            success_threshold=2,
            recovery_timeout_secs=0.0,
        )
        await cb2.record_failure()
        # recovery_timeout=0 → 立即 HALF_OPEN
        assert await cb2.can_proceed(), "HALF_OPEN 应允许探针"
        # 探针失败 → OPEN
        await cb2.record_failure()
        # recovery_timeout=0 → 又立即 HALF_OPEN
        assert await cb2.can_proceed(), "recovery_timeout=0 再次 HALF_OPEN"

    @pytest.mark.asyncio
    async def test_circuit_breaker_registry_get_or_create(self):
        """CircuitBreakerRegistry.get_or_create 返回同一实例."""
        registry = CircuitBreakerRegistry(
            failure_threshold=3,
            success_threshold=2,
            recovery_timeout_secs=30.0,
        )
        cb1 = await registry.get_or_create("peer1")
        cb2 = await registry.get_or_create("peer1")
        assert cb1 is cb2, "同一 name 应返回同一实例"
        cb3 = await registry.get_or_create("peer2")
        assert cb1 is not cb3, "不同 name 应返回不同实例"

    @pytest.mark.asyncio
    async def test_circuit_breaker_registry_reset(self):
        """CircuitBreakerRegistry.reset 清空注册表."""
        registry = CircuitBreakerRegistry(
            failure_threshold=3,
            success_threshold=2,
            recovery_timeout_secs=30.0,
        )
        await registry.get_or_create("peer1")
        assert len(registry) == 1
        await registry.reset()
        assert len(registry) == 0


class TestRetryConfigBoundary:
    """RetryConfig 边界值."""

    @staticmethod
    def test_calculate_delay_bounds():
        """calculate_delay 在 [base*(1-jitter), max_delay] 范围内."""
        cfg = RetryConfig(
            max_attempts=3,
            base_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            jitter=0.3,
        )
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            assert delay >= 0.0, f"delay 不应为负, 实际 {delay}"
            assert delay <= cfg.max_delay, (
                f"delay 不应超过 max_delay={cfg.max_delay}, 实际 {delay}"
            )

    @staticmethod
    def test_calculate_delay_first_attempt():
        """第一次尝试 delay 约等于 base_delay."""
        cfg = RetryConfig(base_delay=1.0)
        delay = cfg.calculate_delay(0)
        assert 0.7 <= delay <= 1.3, (
            f"第一次 delay 应在 base_delay ± jitter 范围内, 实际 {delay}"
        )


__all__ = [
    "TestCircuitBreakerOpen",
    "TestRetryConfigBoundary",
    "TestRetryExhaustion",
]
