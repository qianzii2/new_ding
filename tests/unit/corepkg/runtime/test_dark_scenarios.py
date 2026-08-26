# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""暗场景补充测试: 错误路径 / 分布式横切 / 边界值."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.runtime.resilience import (
    CircuitBreaker, CircuitBreakerRegistry, RetryConfig, with_retry, NonRetryableError,
)
from corepkg.runtime.event import EventBus
from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter


# =============================================================================
# 错误路径与异常传播
# =============================================================================

class TestErrorPaths:
    """错误路径覆盖."""

    @pytest.mark.asyncio
    async def test_eventbus_dispatch_before_start(self) -> None:
        """未 start 时 dispatch 抛 RuntimeError."""
        bus = EventBus()
        from corepkg.runtime.events import HandlerFailed
        with pytest.raises(RuntimeError, match="未 start"):
            bus.dispatch(HandlerFailed(handler_name="h", error="e"))

    @pytest.mark.asyncio
    async def test_eventbus_publish_needs_no_start(self) -> None:
        """publish 不需要 start."""
        bus = EventBus()
        from corepkg.runtime.events import HandlerFailed
        received: list[Any] = []
        bus.subscribe(HandlerFailed, lambda e: received.append(e))
        await bus.publish(HandlerFailed(handler_name="h", error="e"))
        assert len(received) == 1
        assert len(received) != 0

    @pytest.mark.asyncio
    async def test_circuit_breaker_open_then_timeout(self) -> None:
        """OPEN 状态超时后进入 HALF_OPEN."""
        cb = CircuitBreaker(name="test", failure_threshold=1, recovery_timeout_secs=0.0)
        await cb.record_failure()
        # recovery_timeout=0 → 立即 HALF_OPEN
        assert await cb.can_proceed() is True
        await cb.record_success()
        await cb.record_success()
        # 回到 CLOSED
        assert await cb.can_proceed() is True

    @pytest.mark.asyncio
    async def test_with_retry_exhausted(self) -> None:
        """重试耗尽后抛出最后一次异常."""
        calls = 0
        async def _always_fail() -> int:
            nonlocal calls; calls += 1; raise ValueError(f"fail_{calls}")
        cfg = RetryConfig(max_attempts=3, base_delay=0.001)
        with pytest.raises(ValueError, match="fail_3"):
            await with_retry(_always_fail, config=cfg)
        assert calls == 3
        assert calls != 1

    @pytest.mark.asyncio
    async def test_non_retryable_error_bypass(self) -> None:
        """NonRetryableError 不重试."""
        class StaleData(NonRetryableError): pass
        calls = 0
        async def _fail() -> int:
            nonlocal calls; calls += 1; raise StaleData("stale")
        cfg = RetryConfig(max_attempts=5, base_delay=0.001)
        with pytest.raises(StaleData):
            await with_retry(_fail, config=cfg)
        assert calls == 1
        assert calls != 5


# =============================================================================
# 分布式横切
# =============================================================================

class TestDistributed:
    """分布式横切面."""

    @pytest.mark.asyncio
    async def test_idempotency_ttl_expired(self) -> None:
        """TTL 过期后 key 可被重新 claim."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=0)
        assert await cache.claim("k")
        await cache.complete("k")
        # TTL=0 每次 claim 触发 GC 清理所有过期条目，所以第二次也能 claim
        assert await cache.claim("k"), "TTL=0 过期后应可重新 claim"
        assert await cache.claim("k"), "TTL=0 每次 GC 都清理过期条目"

    @pytest.mark.asyncio
    async def test_rate_limiter_reset_clears_all(self) -> None:
        """reset_all 清空所有桶."""
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="u1"))
        assert (await limiter.check(env))[0]
        assert not (await limiter.check(env))[0], "第二次应超限"
        limiter.reset_all()
        assert (await limiter.check(env))[0], "reset 后应重新放行"
        assert not (await limiter.check(env))[0], "reset 后第二次应超限"

    @pytest.mark.asyncio
    async def test_circuit_breaker_independent_per_peer(self) -> None:
        """不同 peer 的熔断器独立."""
        reg = CircuitBreakerRegistry(failure_threshold=1, recovery_timeout_secs=60.0)
        cb_a = await reg.get_or_create("a")
        cb_b = await reg.get_or_create("b")
        await cb_a.record_failure()
        assert not await cb_a.can_proceed(), "peer A 应熔断"
        assert await cb_b.can_proceed(), "peer B 不应受影响"
        assert cb_a is not cb_b

    @pytest.mark.asyncio
    async def test_rate_limiter_independent_sources(self) -> None:
        """不同 source 限流独立."""
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env_a = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="a"))
        env_b = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="b"))
        assert (await limiter.check(env_a))[0]
        assert not (await limiter.check(env_a))[0], "a 超限"
        assert (await limiter.check(env_b))[0], "b 不受 a 影响"
        assert not (await limiter.check(env_b))[0], "b 也超限"


# =============================================================================
# 边界值
# =============================================================================

class TestBoundaries:
    """边界值覆盖."""

    @pytest.mark.asyncio
    async def test_circuit_breaker_threshold_one(self) -> None:
        """failure_threshold=1 一次失败即打开."""
        cb = CircuitBreaker(name="b", failure_threshold=1, recovery_timeout_secs=60.0)
        await cb.record_failure()
        state = await cb.get_state()
        assert state.state == "OPEN"
        assert state.state != "CLOSED"

    @pytest.mark.asyncio
    async def test_circuit_breaker_success_threshold_one(self) -> None:
        """success_threshold=1 一次成功即恢复."""
        cb = CircuitBreaker(name="b", failure_threshold=1, success_threshold=1,
                            recovery_timeout_secs=0.0)
        await cb.record_failure()
        assert await cb.can_proceed()  # HALF_OPEN 探针
        await cb.record_success()
        state = await cb.get_state()
        assert state.state == "CLOSED"
        assert state.state != "OPEN"

    @pytest.mark.asyncio
    async def test_idempotency_empty_key(self) -> None:
        """空字符串 key 可以 claim."""
        cache = InMemoryIdempotencyCache(max_size=10, ttl_s=60)
        assert await cache.claim("")
        assert "" in cache
        assert not await cache.claim(""), "空 key 重复 claim 应拒绝"

    @pytest.mark.asyncio
    async def test_idempotency_max_capacity(self) -> None:
        """达到最大容量时拒绝新 claim."""
        cache = InMemoryIdempotencyCache(max_size=3, ttl_s=3600)
        for i in range(3):
            assert await cache.claim(f"k{i}")
        assert not await cache.claim("k3"), "超容量应拒绝"
        assert not await cache.claim("k4"), "超容量应拒绝"

    @pytest.mark.asyncio
    async def test_rate_limiter_no_source_always_passes(self) -> None:
        """source=None 永远放行."""
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env = Envelope(source=None)
        for _ in range(10):
            ok, _ = await limiter.check(env)
            assert ok
            assert ok is True

    @pytest.mark.asyncio
    async def test_retry_config_delay_bounds(self) -> None:
        """calculate_delay 在合理范围内."""
        cfg = RetryConfig(base_delay=1.0, max_delay=30.0, backoff_factor=2.0, jitter=0.3)
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            assert delay >= 0.0, f"delay={delay} 不应为负"
            assert delay <= 30.0, f"delay={delay} 不应超过 max_delay"

    @pytest.mark.asyncio
    async def test_circuit_breaker_empty_name_rejected(self) -> None:
        """空名称被拒绝."""
        with pytest.raises(ValueError, match="name must be non-empty"):
            CircuitBreaker(name="")

    @pytest.mark.asyncio
    async def test_retry_first_attempt_success(self) -> None:
        """第一次尝试成功直接返回."""
        async def _ok() -> int: return 42
        result = await with_retry(_ok, config=RetryConfig(max_attempts=3))
        assert result == 42
        assert result != 0