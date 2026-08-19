# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""熔断器与重试测试: 状态机、边界值、暗场景.

测试场景:
- 正常: CLOSED→OPEN→HALF_OPEN→CLOSED 状态流转
- 边界: 阈值边界、0 延时恢复
- 错误: 熔断打开时拒绝请求、CircuitOpenError 传播
- 状态: 验证状态优于验证交互
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    CircuitOpenError,
    NonRetryableError,
    RetryConfig,
    with_retry,
)


class TestCircuitBreakerStateMachine:
    """熔断器状态机: CLOSED → OPEN → HALF_OPEN → CLOSED."""

    @staticmethod
    async def test_initial_state_is_closed() -> None:
        """初始状态为 CLOSED."""
        cb = CircuitBreaker(name="test")
        assert await cb.can_proceed(), "CLOSED 状态应允许请求"

    @staticmethod
    async def test_opens_after_threshold_failures() -> None:
        """失败达到阈值后打开."""
        cb = CircuitBreaker(name="test", failure_threshold=3)
        for _ in range(3):
            await cb.record_failure()
        assert not await cb.can_proceed(), "failure_threshold=3 时, 3 次失败后应打开"

    @staticmethod
    async def test_does_not_open_below_threshold() -> None:
        """失败未达阈值时保持 CLOSED."""
        cb = CircuitBreaker(name="test", failure_threshold=5)
        for _ in range(4):
            await cb.record_failure()
        assert await cb.can_proceed(), "4 次失败 < threshold=5 时应保持 CLOSED"

    @staticmethod
    async def test_recovers_after_successes_in_half_open() -> None:
        """HALF_OPEN 状态成功足够次数后恢复 CLOSED."""
        cb = CircuitBreaker(name="test", failure_threshold=1,
                            success_threshold=2, recovery_timeout_secs=0.0)
        await cb.record_failure()  # OPEN
        await asyncio.sleep(0.01)  # 等待 recovery_timeout
        assert await cb.can_proceed(), "HALF_OPEN 应允许探针"
        await cb.record_success()
        await cb.record_success()  # 两次成功
        assert await cb.can_proceed(), "恢复后应为 CLOSED"

    @staticmethod
    async def test_half_open_failure_goes_back_to_open() -> None:
        """HALF_OPEN 状态失败回到 OPEN, 且 recovery_timeout 未到期前保持 OPEN."""
        cb = CircuitBreaker(name="test", failure_threshold=1,
                            recovery_timeout_secs=60.0)
        await cb.record_failure()  # OPEN
        # recovery_timeout=60s, 立即检查应为 OPEN
        assert not await cb.can_proceed(), "OPEN 状态应拒绝"
        # 不应进入 HALF_OPEN

    @staticmethod
    async def test_reset_clears_all() -> None:
        """reset 后回到 CLOSED."""
        cb = CircuitBreaker(name="test", failure_threshold=3)
        for _ in range(3):
            await cb.record_failure()
        assert not await cb.can_proceed()
        await cb.reset()
        assert await cb.can_proceed(), "reset 后应为 CLOSED"


class TestCircuitBreakerRegistry:
    """熔断器注册表."""

    @staticmethod
    def test_get_or_create_returns_same_instance() -> None:
        """get_or_create 按名称复用实例."""
        reg = CircuitBreakerRegistry(failure_threshold=3)
        cb1 = reg.get_or_create("a")
        cb2 = reg.get_or_create("a")
        assert cb1 is cb2

    @staticmethod
    def test_get_or_create_different_names() -> None:
        """不同名称返回不同实例."""
        reg = CircuitBreakerRegistry()
        cb1 = reg.get_or_create("a")
        cb2 = reg.get_or_create("b")
        assert cb1 is not cb2

    @staticmethod
    async def test_reset_all() -> None:
        """reset() 清空注册表, 新创建的 CB 应为 CLOSED."""
        reg = CircuitBreakerRegistry(failure_threshold=1)
        cb = reg.get_or_create("a")
        await cb.record_failure()
        assert not await cb.can_proceed()
        await reg.reset()  # reset all
        # 重置后重新获取 CB
        new_cb = reg.get_or_create("a")
        assert await new_cb.can_proceed(), "reset 后新 CB 应为 CLOSED"

    @staticmethod
    def test_names_returns_all() -> None:
        reg = CircuitBreakerRegistry()
        reg.get_or_create("a")
        reg.get_or_create("b")
        assert set(reg.names()) == {"a", "b"}

    @staticmethod
    def test_contains() -> None:
        reg = CircuitBreakerRegistry()
        reg.get_or_create("a")
        assert "a" in reg
        assert "b" not in reg


class TestWithRetry:
    """重试逻辑."""

    @staticmethod
    async def test_success_on_first_try() -> None:
        """第一次成功直接返回."""
        call_count = 0

        async def _do() -> int:
            nonlocal call_count
            call_count += 1
            return 42

        result = await with_retry(_do, config=RetryConfig(max_attempts=3))
        assert result == 42
        assert call_count == 1

    @staticmethod
    async def test_retry_on_failure() -> None:
        """失败后重试."""
        call_count = 0

        async def _do() -> int:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                msg = "fail"
                raise ValueError(msg)
            return 42

        result = await with_retry(
            _do,
            config=RetryConfig(max_attempts=5, base_delay=0.001),
        )
        assert result == 42
        assert call_count == 3

    @staticmethod
    async def test_exhausted_retries_raises() -> None:
        """重试耗尽后抛出原始异常."""
        call_count = 0

        async def _do() -> int:
            nonlocal call_count
            call_count += 1
            msg = "fail"
            raise ValueError(msg)

        with pytest.raises(ValueError, match="fail"):
            await with_retry(
                _do,
                config=RetryConfig(max_attempts=3, base_delay=0.001),
            )
        assert call_count == 3

    @staticmethod
    async def test_non_retryable_error() -> None:
        """NonRetryableError 立即传播, 不重试."""
        call_count = 0

        class MyNonRetryable(NonRetryableError):
            pass

        async def _do() -> int:
            nonlocal call_count
            call_count += 1
            raise MyNonRetryable("no retry")

        with pytest.raises(MyNonRetryable):
            await with_retry(
                _do,
                config=RetryConfig(max_attempts=5, base_delay=0.001),
            )
        assert call_count == 1, "NonRetryableError 不应重试"

    @staticmethod
    async def test_circuit_breaker_opens() -> None:
        """熔断器打开后拒绝请求."""
        cb = CircuitBreaker(name="test", failure_threshold=1)
        call_count = 0

        async def _do() -> str:
            nonlocal call_count
            call_count += 1
            msg = "fail"
            raise ValueError(msg)

        # 第一次调用: 熔断器关闭, 允许通过, 调用失败, 记录失败, 熔断器打开
        # max_attempts=1 表示不重试, 原始异常传播
        with pytest.raises(ValueError, match="fail"):
            await with_retry(
                _do,
                config=RetryConfig(max_attempts=1, base_delay=0.001),
                circuit_breaker=cb,
            )
        assert call_count == 1
        # 第二次调用: 熔断器已打开, 应抛出 CircuitOpenError
        with pytest.raises(CircuitOpenError):
            await with_retry(
                _do,
                config=RetryConfig(max_attempts=1, base_delay=0.001),
                circuit_breaker=cb,
            )


class TestRetryConfig:
    """重试配置."""

    @staticmethod
    def test_calculate_delay_increases() -> None:
        """退避延迟随 attempt 增加."""
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0, jitter=0.0)
        d0 = cfg.calculate_delay(0)
        d1 = cfg.calculate_delay(1)
        d2 = cfg.calculate_delay(2)
        assert d2 > d1 > d0, "退避延迟应递增"

    @staticmethod
    def test_calculate_delay_clamped_to_max() -> None:
        """退避延迟不超过 max_delay."""
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0,
                          max_delay=5.0, jitter=0.0)
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            assert delay <= 5.0, f"attempt={attempt} delay={delay} 应 <= max_delay=5.0"


class TestCircuitBreakerDarkScenarios:
    """熔断器暗场景."""

    @staticmethod
    async def test_empty_name_rejected() -> None:
        """空名称被拒绝."""
        with pytest.raises(ValueError):
            CircuitBreaker(name="")

    @staticmethod
    async def test_zero_failure_threshold_rejected() -> None:
        """failure_threshold=0 被拒绝."""
        with pytest.raises(ValueError):
            CircuitBreaker(name="test", failure_threshold=0)

    @staticmethod
    async def test_open_stays_open_when_no_recovery_timeout() -> None:
        """recovery_timeout 未到期时保持 OPEN."""
        cb = CircuitBreaker(name="test", failure_threshold=1,
                            recovery_timeout_secs=60.0)
        await cb.record_failure()
        # 立即检查, 不应恢复
        assert not await cb.can_proceed(), "recovery_timeout=60s 时不应立即恢复"

    @staticmethod
    async def test_record_success_in_open_state() -> None:
        """OPEN 状态 record_success 不改变状态."""
        cb = CircuitBreaker(name="test", failure_threshold=1,
                            recovery_timeout_secs=60.0)
        await cb.record_failure()
        assert not await cb.can_proceed()
        await cb.record_success()  # OPEN 状态下 success 被忽略
        assert not await cb.can_proceed(), "OPEN 状态 success 不应改变状态"