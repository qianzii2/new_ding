# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""限流器测试: 滑动窗口限流 + 令牌桶限流.

参照 Resilience4j RateLimiter 测试模式:
- 边界值: 恰好达到阈值 vs 差一次
- 独立 source: 不同 source 互相不干扰
- 参数校验: 非法参数被拒绝
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter


def _make_env(kind: str = "dingtalk", name: str = "user1") -> Envelope:
    return Envelope(source=SourceRef(kind=SourceKind(kind), name=name))


class TestSlidingWindow:
    """滑动窗口限流器."""

    @staticmethod
    async def test_within_limit_allows() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=5, window_seconds=60.0)
        env = _make_env()
        for i in range(5):
            ok, reason = await limiter.check(env)
            assert ok, f"第 {i + 1} 次应放行"
            assert reason is None

    @staticmethod
    async def test_over_limit_blocks() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=3, window_seconds=60.0)
        env = _make_env()
        for _ in range(3):
            assert (await limiter.check(env))[0]
        ok, reason = await limiter.check(env)
        assert not ok, "第 4 次应被拒绝"
        assert reason is not None

    @staticmethod
    async def test_different_sources_independent() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env1 = _make_env(name="user1")
        env2 = _make_env(name="user2")
        assert (await limiter.check(env1))[0]
        assert not (await limiter.check(env1))[0], "user1 超限"
        assert (await limiter.check(env2))[0], "user2 不受 user1 影响"

    @staticmethod
    async def test_different_kinds_independent() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env_ding = _make_env(kind="dingtalk")
        env_erp = _make_env(kind="erp")
        assert (await limiter.check(env_ding))[0]
        assert not (await limiter.check(env_ding))[0]
        assert (await limiter.check(env_erp))[0], "erp 不受 dingtalk 影响"

    @staticmethod
    async def test_no_source_always_allows() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env = Envelope(source=None)
        for _ in range(10):
            ok, reason = await limiter.check(env)
            assert ok, "source=None 应永远放行"
            assert reason is None

    @staticmethod
    async def test_reset_all_clears_counts() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env = _make_env()
        assert (await limiter.check(env))[0]
        assert not (await limiter.check(env))[0]
        limiter.reset_all()
        assert (await limiter.check(env))[0], "reset 后应重新放行"

    @staticmethod
    async def test_get_usage_returns_current_count() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=5, window_seconds=60.0)
        env = _make_env()
        assert limiter.get_usage(env) == 0
        await limiter.check(env)
        assert limiter.get_usage(env) == 1


class TestTokenBucket:
    """令牌桶限流器."""

    @staticmethod
    async def test_within_capacity_allows() -> None:
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=5)
        env = _make_env()
        for i in range(5):
            ok, reason = await limiter.check(env)
            assert ok, f"第 {i + 1} 次应放行"
            assert reason is None

    @staticmethod
    async def test_over_capacity_blocks() -> None:
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=3)
        env = _make_env()
        for _ in range(3):
            assert (await limiter.check(env))[0]
        ok, reason = await limiter.check(env)
        assert not ok, "第 4 次应被拒绝"
        assert reason is not None

    @staticmethod
    async def test_different_sources_independent() -> None:
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=1)
        env1 = _make_env(name="user1")
        env2 = _make_env(name="user2")
        assert (await limiter.check(env1))[0]
        assert not (await limiter.check(env1))[0], "user1 超限"
        assert (await limiter.check(env2))[0], "user2 不受影响"

    @staticmethod
    async def test_no_source_always_allows() -> None:
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=1)
        env = Envelope(source=None)
        for _ in range(10):
            assert (await limiter.check(env))[0]


class TestRateLimiterValidation:
    """限流器参数校验."""

    @staticmethod
    async def test_sliding_zero_max_rejected() -> None:
        with pytest.raises(ValueError):
            SlidingWindowRateLimiter(max_per_minute=0, window_seconds=60.0)

    @staticmethod
    async def test_token_zero_capacity_rejected() -> None:
        with pytest.raises(ValueError):
            TokenBucketRateLimiter(rate=1.0, capacity=0)

    @staticmethod
    async def test_token_zero_rate_rejected() -> None:
        with pytest.raises(ValueError):
            TokenBucketRateLimiter(rate=0.0, capacity=30)