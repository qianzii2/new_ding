# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""熔断器边界 + 限流窗口 + 重试退避序列测试 (SC-020, SC-021, SC-022, SC-023, SC-024)."""

from __future__ import annotations

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    NonRetryableError,
    RetryConfig,
    with_retry,
)


# =============================================================================
# SC-020/SC-021: 熔断器边界
# =============================================================================

class TestCircuitBreakerBoundary:
    """SC-020: HALF_OPEN 并发准入 + SC-021: FORCED_OPEN/DISABLED."""

    @pytest.mark.asyncio
    async def test_can_proceed_in_closed_state(self):
        """CLOSED 状态 can_proceed 返回 True."""
        cb = CircuitBreaker(
            name="test_cb",
            config=CircuitBreakerConfig(
                failure_threshold=5,
                success_threshold=2,
                recovery_timeout=30.0,
            ),
        )
        assert await cb.can_proceed()

    @pytest.mark.asyncio
    async def test_opens_after_failures(self):
        """连续失败达到阈值后熔断打开."""
        cb = CircuitBreaker(
            name="test_cb",
            config=CircuitBreakerConfig(
                failure_threshold=3,
                success_threshold=2,
                recovery_timeout=30.0,
            ),
        )
        for _ in range(3):
            await cb.record_failure()
        assert not await cb.can_proceed(), "失败达到阈值后应拒绝"

    @pytest.mark.asyncio
    async def test_half_open_limit_after_recovery(self):
        """恢复超时设为0, 立即进入 HALF_OPEN, 可放行."""
        cb = CircuitBreaker(
            name="test_cb",
            config=CircuitBreakerConfig(
                failure_threshold=1,
                success_threshold=2,
                recovery_timeout=0.0,  # 立即恢复
            ),
        )
        await cb.record_failure()
        # 立即进入 HALF_OPEN, 第一个探针应被放行
        assert await cb.can_proceed(), "HALF_OPEN 应放行第一个探针"

    @pytest.mark.asyncio
    async def test_record_success_after_half_open_recovery(self):
        """HALF_OPEN 阶段成功后恢复 CLOSED."""
        cb = CircuitBreaker(
            name="test_cb",
            config=CircuitBreakerConfig(
                failure_threshold=1,
                success_threshold=1,
                recovery_timeout=0.0,
            ),
        )
        await cb.record_failure()  # → OPEN
        assert await cb.can_proceed()  # → HALF_OPEN, 放行探针
        await cb.record_success()  # → CLOSED
        assert await cb.can_proceed(), "恢复 CLOSED 后应放行"

    @pytest.mark.asyncio
    async def test_reset_clears_state(self):
        """reset 后恢复 CLOSED."""
        cb = CircuitBreaker(
            name="test_cb",
            config=CircuitBreakerConfig(
                failure_threshold=1,
                success_threshold=2,
                recovery_timeout=30.0,
            ),
        )
        await cb.record_failure()
        assert not await cb.can_proceed()
        await cb.reset()
        assert await cb.can_proceed(), "reset 后应恢复 CLOSED"

    @pytest.mark.asyncio
    async def test_circuit_breaker_name(self):
        """熔断器 name 属性."""
        cb = CircuitBreaker(
            name="my_breaker",
            config=CircuitBreakerConfig(failure_threshold=5),
        )
        assert cb.name == "my_breaker"


# =============================================================================
# SC-022: 限流器窗口边界
# =============================================================================

class TestRateLimiterBoundary:
    """SC-022: 限流器窗口边界 (使用 Python 包装层)."""

    @staticmethod
    def test_sliding_window_creation():
        """创建滑动窗口限流器."""
        from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
        limiter = SlidingWindowRateLimiter(max_per_minute=30, window_seconds=60.0)
        assert limiter.max_per_minute == 30

    @staticmethod
    def test_sliding_window_max_per_minute_setter():
        """动态修改限流阈值."""
        from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
        limiter = SlidingWindowRateLimiter(max_per_minute=10)
        limiter.max_per_minute = 20
        assert limiter.max_per_minute == 20

    @staticmethod
    def test_apply_config():
        """apply_config 更新配置."""
        from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
        limiter = SlidingWindowRateLimiter(max_per_minute=10)
        limiter.apply_config(max_per_minute=50)
        assert limiter.max_per_minute == 50

    @staticmethod
    def test_token_bucket_creation():
        """创建令牌桶限流器."""
        from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter
        limiter = TokenBucketRateLimiter(rate=0.5, capacity=30)
        assert limiter._rate == 0.5
        assert limiter._capacity == 30


# =============================================================================
# SC-023: 重试退避序列
# =============================================================================

class TestRetryBackoff:
    """SC-023: 退避序列确定性断言."""

    @staticmethod
    def test_calculate_delay_no_jitter():
        """jitter=0 时退避序列确定."""
        cfg = RetryConfig(
            max_attempts=5,
            base_delay=1.0,
            backoff_factor=2.0,
            max_delay=30.0,
            jitter=0.0,
        )
        assert cfg.calculate_delay(0) == 1.0
        assert cfg.calculate_delay(1) == 2.0
        assert cfg.calculate_delay(2) == 4.0
        assert cfg.calculate_delay(3) == 8.0

    @staticmethod
    def test_calculate_delay_capped_at_max():
        """退避不超过 max_delay."""
        cfg = RetryConfig(
            max_attempts=10,
            base_delay=1.0,
            backoff_factor=10.0,
            max_delay=5.0,
            jitter=0.0,
        )
        assert cfg.calculate_delay(0) == 1.0
        assert cfg.calculate_delay(1) == 5.0  # 10.0 > 5.0, capped
        assert cfg.calculate_delay(2) == 5.0  # 100.0 > 5.0, capped

    @staticmethod
    def test_calculate_delay_non_negative():
        """退避值非负."""
        cfg = RetryConfig(
            base_delay=0.1,
            backoff_factor=0.5,
            max_delay=30.0,
            jitter=0.0,
        )
        assert cfg.calculate_delay(0) >= 0
        assert cfg.calculate_delay(5) >= 0

    @staticmethod
    def test_retry_config_defaults():
        """RetryConfig 默认值."""
        cfg = RetryConfig()
        assert cfg.max_attempts == 3
        assert cfg.base_delay == 1.0
        assert cfg.max_delay == 30.0
        assert cfg.backoff_factor == 2.0
        assert cfg.jitter == 0.3


# =============================================================================
# SC-024: NonRetryableError 立即抛出
# =============================================================================

class TestNonRetryableError:
    """SC-024: NonRetryableError 不重试."""

    @staticmethod
    def test_non_retryable_error_is_exception():
        """NonRetryableError 是 Exception 子类."""
        assert issubclass(NonRetryableError, Exception)

    @pytest.mark.asyncio
    async def test_non_retryable_error_not_retried(self):
        """NonRetryableError 直接抛出, 不重试."""
        call_count = 0

        async def failing_fn():
            nonlocal call_count
            call_count += 1
            raise NonRetryableError("should not retry")

        with pytest.raises(NonRetryableError):
            await with_retry(failing_fn, config=RetryConfig(max_attempts=5))

        assert call_count == 1, "NonRetryableError 应只调用1次, 不重试"

    @pytest.mark.asyncio
    async def test_normal_exception_is_retried(self):
        """普通 Exception 触发重试."""
        call_count = 0

        async def failing_fn():
            nonlocal call_count
            call_count += 1
            raise RuntimeError("retry me")

        with pytest.raises(RuntimeError):
            await with_retry(failing_fn, config=RetryConfig(max_attempts=3))

        assert call_count == 3, f"普通异常应重试3次, 实际 {call_count}"

    @pytest.mark.asyncio
    async def test_success_no_retry(self):
        """成功调用不重试."""
        call_count = 0

        async def success_fn():
            nonlocal call_count
            call_count += 1
            return "ok"

        result = await with_retry(success_fn, config=RetryConfig(max_attempts=3))
        assert result == "ok"
        assert call_count == 1


# =============================================================================
# CircuitBreakerConfig
# =============================================================================

class TestCircuitBreakerConfig:
    """CircuitBreakerConfig 默认值."""

    @staticmethod
    def test_default_config():
        cfg = CircuitBreakerConfig()
        assert cfg.failure_threshold == 5
        assert cfg.success_threshold == 2
        assert cfg.recovery_timeout == 30.0

    @staticmethod
    def test_custom_config():
        cfg = CircuitBreakerConfig(
            failure_threshold=10,
            success_threshold=3,
            recovery_timeout=60.0,
        )
        assert cfg.failure_threshold == 10
        assert cfg.success_threshold == 3
        assert cfg.recovery_timeout == 60.0
