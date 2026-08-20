# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: SlidingWindowRateLimiter + TokenBucketRateLimiter.

参照 pydantic-core 模式: Python 直接 import 真实 corecore，不 mock。
"""
from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter


def _make_env(kind: str = "dingtalk", name: str = "user1") -> Envelope:
    return Envelope(source=SourceRef(kind=SourceKind(kind), name=name))


class TestSlidingWindowFFI:
    """SlidingWindowRateLimiter FFI check() 契约."""

    def test_construct_valid(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=30, window_seconds=60.0)
        assert limiter.max_per_minute == 30

    def test_construct_zero_max_rejected(self):
        with pytest.raises(ValueError, match="max_per_window 必须大于 0"):
            SlidingWindowRateLimiter(max_per_minute=0)

    def test_within_limit_allows(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=5, window_seconds=60.0)
        env = _make_env()
        for i in range(5):
            ok, reason = limiter.check(env)
            assert ok, f"第{i+1}次应放行"
            assert reason is None

    def test_over_limit_blocks(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=3, window_seconds=60.0)
        env = _make_env()
        for _ in range(3):
            assert limiter.check(env)[0]
        ok, reason = limiter.check(env)
        assert not ok
        assert reason is not None

    def test_different_sources_independent(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env1 = _make_env(name="user1")
        env2 = _make_env(name="user2")
        assert limiter.check(env1)[0]
        assert not limiter.check(env1)[0]
        assert limiter.check(env2)[0]

    def test_no_source_always_allows(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env = Envelope(source=None)
        for _ in range(10):
            ok, reason = limiter.check(env)
            assert ok
            assert reason is None

    def test_reset_all(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=1, window_seconds=60.0)
        env = _make_env()
        assert limiter.check(env)[0]
        assert not limiter.check(env)[0]
        limiter.reset_all()
        assert limiter.check(env)[0]

    def test_get_usage(self):
        limiter = SlidingWindowRateLimiter(max_per_minute=5, window_seconds=60.0)
        env = _make_env()
        assert limiter.get_usage(env) == 0
        limiter.check(env)
        assert limiter.get_usage(env) == 1


class TestTokenBucketFFI:
    """TokenBucketRateLimiter FFI check() 契约."""

    def test_construct_valid(self):
        limiter = TokenBucketRateLimiter(rate=0.5, capacity=30)
        assert limiter._rate == 0.5
        assert limiter._capacity == 30

    def test_construct_zero_rate_rejected(self):
        with pytest.raises(ValueError):
            TokenBucketRateLimiter(rate=0.0, capacity=30)

    def test_construct_zero_capacity_rejected(self):
        with pytest.raises(ValueError):
            TokenBucketRateLimiter(rate=1.0, capacity=0)

    def test_within_capacity_allows(self):
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=5)
        env = _make_env()
        for i in range(5):
            ok, reason = limiter.check(env)
            assert ok, f"第{i+1}次应放行"
            assert reason is None

    def test_over_capacity_blocks(self):
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=3)
        env = _make_env()
        for _ in range(3):
            assert limiter.check(env)[0]
        ok, reason = limiter.check(env)
        assert not ok
        assert reason is not None

    def test_different_sources_independent(self):
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=1)
        env1 = _make_env(name="user1")
        env2 = _make_env(name="user2")
        assert limiter.check(env1)[0]
        assert not limiter.check(env1)[0]
        assert limiter.check(env2)[0]

    def test_no_source_always_allows(self):
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=1)
        env = Envelope(source=None)
        for _ in range(10):
            assert limiter.check(env)[0]