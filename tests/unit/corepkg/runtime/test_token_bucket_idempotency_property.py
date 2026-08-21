# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""属性测试: TokenBucket 数学不变式 + Idempotency 并发 claim 不变量."""
from __future__ import annotations

import asyncio

import pytest
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from corecore import create_idempotency_store
from corecore import TokenBucketRateLimiter as RustTB


class TestTokenBucketMath:
    """TokenBucket 容量/消耗/retry_after 数学不变式."""

    @given(st.integers(1, 100))
    @settings(max_examples=50)
    @seed(20260822)
    def test_capacity_never_exceeded(self, capacity: int):
        limiter = RustTB(rate=1000.0, capacity=capacity)
        for _ in range(capacity * 2):
            r = limiter.check("test", "u")
            if r.allowed:
                assert r.remaining >= 0
                assert r.remaining <= capacity

    @given(st.integers(1, 50))
    @settings(max_examples=50)
    @seed(20260822)
    def test_consumed_equals_checks(self, capacity: int):
        limiter = RustTB(rate=0.0001, capacity=capacity)
        ok = 0
        for _ in range(capacity):
            if limiter.check("test", "u").allowed:
                ok += 1
        assert limiter.get_usage("test", "u") == capacity - ok

    @given(st.integers(1, 20))
    @settings(max_examples=50)
    @seed(20260822)
    def test_retry_after_non_negative(self, capacity: int):
        limiter = RustTB(rate=1000.0, capacity=capacity)
        for _ in range(capacity):
            limiter.check("test", "u")
        r = limiter.check("test", "u")
        if not r.allowed:
            assert r.retry_after is not None
            assert r.retry_after >= 0.0


class TestIdempotencyConcurrency:
    """Idempotency 并发 claim 不变量."""

    @pytest.mark.asyncio
    async def test_concurrent_claim_single_winner(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        results: list[bool] = []
        async def c():
            results.append(store.claim("shared").claimed)
        await asyncio.gather(*[c() for _ in range(32)])
        assert sum(results) == 1

    @pytest.mark.asyncio
    async def test_concurrent_different_keys(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        results: list[bool] = []
        async def c(i: int):
            results.append(store.claim(f"k{i}").claimed)
        await asyncio.gather(*[c(i) for i in range(32)])
        assert all(results)

    def test_generation_strictly_increasing(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        gens: list[int] = []
        for _ in range(10):
            r = store.claim("k")
            if r.claimed:
                gens.append(r.generation)
                store.release("k", r.generation)
        for i in range(1, len(gens)):
            assert gens[i] > gens[i - 1]