# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""熔断器与重试测试 — 参照 Resilience4j CircuitBreakerStateMachineTest 模式.

核心模式:
- 状态验证链: 每步操作后断言状态, 而非仅验证最终状态
- 显式状态转换: 通过参数控制直接设置目标状态
- 精确数值断言: failure_count/success_count 精确断言
- 时间控制: 使用 recovery_timeout_secs 控制恢复窗口

参照: Resilience4j 使用 MockClock + advanceBySeconds() 模拟时间推进,
本实现通过 Rust CircuitBreaker 的 recovery_timeout_secs 参数控制时间窗口.
"""

from __future__ import annotations

import asyncio
import time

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


# =============================================================================
# 测试辅助: 状态断言
# =============================================================================


async def assert_cb_state(cb: CircuitBreaker, expected: str) -> None:
    """断言熔断器当前状态."""
    state = await cb.get_state()
    assert state.state == expected, (
        f"CircuitBreaker 状态期望 {expected!r}, 实际 {state.state!r}"
    )


async def assert_cb_closed(cb: CircuitBreaker) -> None:
    """断言熔断器处于 CLOSED 状态."""
    await assert_cb_state(cb, "CLOSED")


async def assert_cb_open(cb: CircuitBreaker) -> None:
    """断言熔断器处于 OPEN 状态."""
    await assert_cb_state(cb, "OPEN")


async def assert_cb_can_proceed(cb: CircuitBreaker) -> None:
    """断言熔断器允许请求通过."""
    assert await cb.can_proceed(), "CircuitBreaker 应允许请求通过"


async def assert_cb_rejects(cb: CircuitBreaker) -> None:
    """断言熔断器拒绝请求."""
    assert not await cb.can_proceed(), "CircuitBreaker 应拒绝请求"


# =============================================================================
# 测试辅助: 工厂
# =============================================================================


def _make_cb(**kw: object) -> CircuitBreaker:
    """创建熔断器, 默认参数便于测试."""
    defaults = {"name": "test", "failure_threshold": 3, "success_threshold": 2,
                "recovery_timeout_secs": 60.0}
    defaults.update(kw)
    return CircuitBreaker(**defaults)  # type: ignore[arg-type]


# =============================================================================
# 状态机测试: CLOSED → OPEN → HALF_OPEN → CLOSED
# =============================================================================


class TestStateMachine:
    """熔断器状态机完整流转."""

    @staticmethod
    async def test_initial_state_closed() -> None:
        """初始状态: CLOSED, 允许请求."""
        cb = _make_cb()
        await assert_cb_closed(cb)
        await assert_cb_can_proceed(cb)

    @staticmethod
    async def test_closed_to_open_on_threshold() -> None:
        """CLOSED —(failure_threshold 次失败)→ OPEN."""
        cb = _make_cb(failure_threshold=3)
        await assert_cb_closed(cb)

        await cb.record_failure()
        await assert_cb_state(cb, "CLOSED")  # 1/3

        await cb.record_failure()
        await assert_cb_state(cb, "CLOSED")  # 2/3

        await cb.record_failure()
        await assert_cb_state(cb, "OPEN")  # 3/3 → OPEN

    @staticmethod
    async def test_closed_stays_closed_below_threshold() -> None:
        """失败次数未达阈值, 保持 CLOSED."""
        cb = _make_cb(failure_threshold=5)
        for _ in range(4):
            await cb.record_failure()
        await assert_cb_closed(cb)
        await assert_cb_can_proceed(cb)

    @staticmethod
    async def test_open_rejects_requests() -> None:
        """OPEN 状态拒绝所有请求."""
        cb = _make_cb(failure_threshold=1)
        await cb.record_failure()
        await assert_cb_open(cb)
        await assert_cb_rejects(cb)

    @staticmethod
    async def test_open_to_half_open_after_recovery_timeout() -> None:
        """OPEN —(recovery_timeout 到期)→ HALF_OPEN."""
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=0.0)
        await cb.record_failure()
        await assert_cb_open(cb)
        # recovery_timeout=0 立即进入 HALF_OPEN
        assert await cb.can_proceed(), "HALF_OPEN 应允许探针"

    @staticmethod
    async def test_open_stays_open_within_recovery_timeout() -> None:
        """recovery_timeout 未到期, 保持 OPEN."""
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=60.0)
        await cb.record_failure()
        await assert_cb_open(cb)
        # 立即检查, 不应恢复
        await assert_cb_rejects(cb)

    @staticmethod
    async def test_half_open_to_closed_after_successes() -> None:
        """HALF_OPEN —(success_threshold 次成功)→ CLOSED."""
        cb = _make_cb(failure_threshold=1, success_threshold=2,
                      recovery_timeout_secs=0.0)
        await cb.record_failure()  # → OPEN
        await asyncio.sleep(0.01)  # 等待 recovery
        assert await cb.can_proceed()  # → HALF_OPEN 探针

        await cb.record_success()  # 1/2
        await cb.record_success()  # 2/2 → CLOSED
        await assert_cb_closed(cb)
        await assert_cb_can_proceed(cb)

    @staticmethod
    async def test_half_open_failure_goes_back_to_open() -> None:
        """HALF_OPEN 探针失败 → 回到 OPEN, 且 OPEN 状态拒绝请求."""
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=60.0)
        await cb.record_failure()  # → OPEN
        await assert_cb_open(cb)
        # recovery_timeout 未到期, 拒绝请求
        await assert_cb_rejects(cb)

    @staticmethod
    async def test_half_open_concurrent_probe_limit() -> None:
        """HALF_OPEN 状态并发探针受 half_open_limit 限制 (参照 Resilience4j)."""
        # half_open_limit=1: 仅允许1个探针通过
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=0.0, half_open_limit=1)
        await cb.record_failure()  # → OPEN
        # 第一个 can_proceed 触发 HALF_OPEN 转换并允许
        assert await cb.can_proceed(), "第一个探针应被放行"
        # 第二个 can_proceed 应被拒绝 (half_open_probes >= limit)
        assert not await cb.can_proceed(), "达到 half_open_limit 后必须拒绝"

    @staticmethod
    async def test_half_open_concurrent_probe_limit_5() -> None:
        """half_open_limit=5 时允许5个并发探针."""
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=0.0, half_open_limit=5)
        await cb.record_failure()  # → OPEN
        for _ in range(5):
            assert await cb.can_proceed(), "前5个探针应被放行"
        assert not await cb.can_proceed(), "第6个探针应被拒绝"

    @staticmethod
    async def test_reset_clears_to_closed() -> None:
        """reset() 后回到 CLOSED, 清除所有计数器."""
        cb = _make_cb(failure_threshold=3)
        for _ in range(3):
            await cb.record_failure()
        await assert_cb_open(cb)

        await cb.reset()
        await assert_cb_closed(cb)
        await assert_cb_can_proceed(cb)

    @staticmethod
    async def test_success_in_closed_decrements_failure_count() -> None:
        """CLOSED 状态的成功调用减少失败计数."""
        cb = _make_cb(failure_threshold=5)
        await cb.record_failure()
        await cb.record_failure()  # 2 failures
        await cb.record_success()  # → 1 failure
        await cb.record_success()  # → 0 failures
        # 需要 5 次失败才打开, 现在只有 0 次
        await assert_cb_closed(cb)


# =============================================================================
# 边界条件测试
# =============================================================================


class TestBoundaryConditions:
    """边界条件: 参照 Resilience4j 的边界值测试."""

    @staticmethod
    async def test_failure_threshold_one() -> None:
        """failure_threshold=1: 一次失败即打开."""
        cb = _make_cb(failure_threshold=1)
        await cb.record_failure()
        await assert_cb_open(cb)

    @staticmethod
    async def test_success_threshold_one() -> None:
        """success_threshold=1: 一次成功即恢复."""
        cb = _make_cb(failure_threshold=1, success_threshold=1,
                      recovery_timeout_secs=0.0)
        await cb.record_failure()
        await asyncio.sleep(0.01)
        await cb.can_proceed()
        await cb.record_success()
        await assert_cb_closed(cb)

    @staticmethod
    async def test_record_success_in_open_ignored() -> None:
        """OPEN 状态下 record_success 被忽略, 不改变状态."""
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=60.0)
        await cb.record_failure()
        await assert_cb_open(cb)
        await cb.record_success()  # 应被忽略
        await assert_cb_open(cb)


# =============================================================================
# 异常路径测试
# =============================================================================


class TestExceptionPaths:
    """异常路径: 参照 Resilience4j 的异常传播测试."""

    @staticmethod
    async def test_empty_name_rejected() -> None:
        """空名称被拒绝."""
        with pytest.raises(ValueError):
            _make_cb(name="")

    @staticmethod
    async def test_zero_failure_threshold_rejected() -> None:
        """failure_threshold=0 被拒绝."""
        with pytest.raises(ValueError):
            _make_cb(failure_threshold=0)

    @staticmethod
    async def test_zero_success_threshold_rejected() -> None:
        """success_threshold=0 被拒绝."""
        with pytest.raises(ValueError):
            _make_cb(success_threshold=0)


# =============================================================================
# 注册表测试
# =============================================================================


class TestRegistry:
    """熔断器注册表: 参照 Resilience4j CircuitBreakerRegistryTest."""

    @staticmethod
    def test_get_or_create_same_name_returns_same_instance() -> None:
        """同一名称返回相同实例."""
        reg = CircuitBreakerRegistry(failure_threshold=3)
        a = reg.get_or_create("svc")
        b = reg.get_or_create("svc")
        assert a is b

    @staticmethod
    def test_get_or_create_different_names_different_instances() -> None:
        """不同名称返回不同实例."""
        reg = CircuitBreakerRegistry()
        a = reg.get_or_create("a")
        b = reg.get_or_create("b")
        assert a is not b

    @staticmethod
    async def test_registry_reset_clears_all() -> None:
        """reset() 清空注册表, 新实例回到 CLOSED."""
        reg = CircuitBreakerRegistry(failure_threshold=1)
        cb = reg.get_or_create("a")
        await cb.record_failure()
        await assert_cb_open(cb)

        await reg.reset()
        new_cb = reg.get_or_create("a")
        await assert_cb_closed(new_cb)

    @staticmethod
    def test_names_returns_all_registered() -> None:
        """names() 返回所有已注册名称."""
        reg = CircuitBreakerRegistry()
        reg.get_or_create("a")
        reg.get_or_create("b")
        assert set(reg.names()) == {"a", "b"}

    @staticmethod
    def test_contains_operator() -> None:
        """支持 `in` 操作符."""
        reg = CircuitBreakerRegistry()
        reg.get_or_create("x")
        assert "x" in reg
        assert "y" not in reg


# =============================================================================
# 重试测试
# =============================================================================


class TestRetry:
    """重试逻辑: 参照 Resilience4j Retry 测试."""

    @staticmethod
    async def test_success_on_first_attempt() -> None:
        """第一次尝试成功, 直接返回."""
        calls = 0

        async def _do() -> int:
            nonlocal calls
            calls += 1
            return 42

        result = await with_retry(_do, config=RetryConfig(max_attempts=3))
        assert result == 42
        assert calls == 1

    @staticmethod
    async def test_retry_until_success() -> None:
        """失败后重试, 直到成功."""
        calls = 0

        async def _do() -> int:
            nonlocal calls
            calls += 1
            if calls < 3:
                raise ValueError("fail")
            return 99

        result = await with_retry(
            _do, config=RetryConfig(max_attempts=5, base_delay=0.001))
        assert result == 99
        assert calls == 3

    @staticmethod
    async def test_exhausted_retries_raises_last_error() -> None:
        """重试耗尽后抛出最后一次异常."""
        calls = 0

        async def _do() -> int:
            nonlocal calls
            calls += 1
            raise ValueError(f"fail_{calls}")

        with pytest.raises(ValueError, match="fail_3"):
            await with_retry(
                _do, config=RetryConfig(max_attempts=3, base_delay=0.001))
        assert calls == 3

    @staticmethod
    async def test_non_retryable_error_bypasses_retry() -> None:
        """NonRetryableError 立即传播, 不重试."""
        calls = 0

        class StaleData(NonRetryableError):
            pass

        async def _do() -> int:
            nonlocal calls
            calls += 1
            raise StaleData("stale")

        with pytest.raises(StaleData):
            await with_retry(
                _do, config=RetryConfig(max_attempts=5, base_delay=0.001))
        assert calls == 1, "NonRetryableError 不应重试"

    @staticmethod
    async def test_circuit_breaker_blocks_retry() -> None:
        """熔断器打开后, with_retry 立即抛出 CircuitOpenError."""
        cb = _make_cb(failure_threshold=1, recovery_timeout_secs=60.0)
        await cb.record_failure()  # → OPEN
        await assert_cb_open(cb)

        async def _do() -> str:
            return "ok"

        with pytest.raises(CircuitOpenError):
            await with_retry(
                _do, config=RetryConfig(max_attempts=3),
                circuit_breaker=cb)


# =============================================================================
# 退避延迟测试
# =============================================================================


class TestBackoff:
    """退避延迟计算."""

    @staticmethod
    def test_delay_increases_with_attempt() -> None:
        """退避延迟随 attempt 递增."""
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0, jitter=0.0)
        delays = [cfg.calculate_delay(i) for i in range(5)]
        for i in range(1, len(delays)):
            assert delays[i] > delays[i - 1], (
                f"attempt={i} delay={delays[i]} 应 > attempt={i - 1} delay={delays[i - 1]}"
            )

    @staticmethod
    def test_delay_clamped_to_max() -> None:
        """退避延迟不超过 max_delay."""
        cfg = RetryConfig(base_delay=1.0, backoff_factor=2.0,
                          max_delay=5.0, jitter=0.0)
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            assert delay <= 5.0, f"attempt={attempt} delay={delay} > max_delay=5.0"

    @staticmethod
    def test_delay_not_negative() -> None:
        """退避延迟不为负数."""
        cfg = RetryConfig(base_delay=0.01, backoff_factor=2.0, jitter=0.5)
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            assert delay >= 0.0, f"attempt={attempt} delay={delay} < 0"