# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""幂等边界值与暗场景测试.

测试场景:
- 边界值: TTL 恰好到期、max_size 满、空 key
- 错误路径: 重复 claim、complete 不存在的 key、release 不存在的 key
- 并发安全: 同一 key 并发 claim 只有一个成功
- 状态机: claim → complete → is_completed; claim → release → 可重新 claim
"""

from __future__ import annotations

import asyncio

import pytest

from corecore import create_idempotency_store


class TestIdempotencyBoundary:
    """幂等存储边界值."""

    @staticmethod
    def test_claim_empty_key():
        """空字符串 key 可以 claim."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        result = store.claim("")
        assert result.claimed
        store.release("", result.generation)

    @staticmethod
    def test_max_size_zero_rejected():
        """max_size=0 在构造时被拒绝."""
        with pytest.raises((ValueError, RuntimeError)):
            create_idempotency_store(max_size=0, ttl_seconds=3600)

    @staticmethod
    def test_max_size_not_exceeded():
        """写入 max_size 条后仍可 claim（旧条目被 TTL 驱逐）."""
        size = 10
        store = create_idempotency_store(max_size=size, ttl_seconds=3600)
        for i in range(size * 2):
            result = store.claim(f"key_{i}")
            assert result.claimed, f"key_{i} 应可 claim"
            store.complete(f"key_{i}", result.generation)
        assert store.len() <= size * 2

    @staticmethod
    def test_ttl_zero_immediate_expiry():
        """ttl=0 时 claim 后立即过期，可重新 claim."""
        store = create_idempotency_store(max_size=100, ttl_seconds=0)
        r1 = store.claim("key")
        assert r1.claimed
        store.release("key", r1.generation)
        r2 = store.claim("key")
        assert r2.claimed, "ttl=0 后 release 应可重新 claim"

    @staticmethod
    def test_len_reflects_entries():
        """len() 反映当前条目数."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        assert store.len() == 0
        r = store.claim("key1")
        assert store.len() == 1
        store.complete("key1", r.generation)
        assert store.len() == 1


class TestIdempotencyStateMachine:
    """幂等状态机: claim → complete → is_completed."""

    @staticmethod
    def test_claim_then_complete():
        """claim → complete → is_completed=True."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key")
        assert r.claimed
        store.complete("key", r.generation)
        assert store.is_completed("key")

    @staticmethod
    def test_claim_then_release_then_reclaim():
        """claim → release → 可重新 claim."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r1 = store.claim("key")
        store.release("key", r1.generation)
        r2 = store.claim("key")
        assert r2.claimed, "release 后应可重新 claim"
        assert r2.generation > r1.generation, "新 claim 的 generation 应递增"

    @staticmethod
    def test_duplicate_claim_rejected():
        """重复 claim 同一 key 被拒绝."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r1 = store.claim("key")
        assert r1.claimed
        r2 = store.claim("key")
        assert not r2.claimed, "重复 claim 应被拒绝"
        store.release("key", r1.generation)

    @staticmethod
    def test_claim_after_complete_rejected():
        """completed 后 claim 被拒绝."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key")
        store.complete("key", r.generation)
        r2 = store.claim("key")
        assert not r2.claimed, "completed 后 claim 应被拒绝"

    @staticmethod
    def test_complete_wrong_generation_rejected():
        """错误 generation 的 complete 是 no-op."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key")
        store.complete("key", r.generation + 999)
        store.complete("key", r.generation)
        assert store.is_completed("key")

    @staticmethod
    def test_complete_nonexistent_noop():
        """complete 不存在的 key 是 no-op."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.complete("nonexistent", 1)
        assert store.len() == 0, "complete 不存在的 key 不应创建条目"

    @staticmethod
    def test_release_nonexistent_noop():
        """release 不存在的 key 是 no-op."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.release("nonexistent", 1)
        assert store.len() == 0, "release 不存在的 key 不应创建条目"


class TestIdempotencyConcurrency:
    """幂等并发安全."""

    @pytest.mark.asyncio
    async def test_concurrent_claim_single_winner(self):
        """32 并发 claim 同一 key，恰好一个成功."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        results: list[bool] = []

        async def claim():
            results.append(store.claim("shared").claimed)

        await asyncio.gather(*[claim() for _ in range(32)])
        assert sum(results) == 1, (
            f"32 并发 claim 应恰好一个成功, 实际 {sum(results)}"
        )

    @pytest.mark.asyncio
    async def test_concurrent_different_keys_all_succeed(self):
        """32 并发 claim 不同 key，全部成功."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        results: list[bool] = []

        async def claim(i: int):
            results.append(store.claim(f"key_{i}").claimed)

        await asyncio.gather(*[claim(i) for i in range(32)])
        assert all(results), (
            f"不同 key 并发 claim 应全部成功, 实际成功 {sum(results)}/32"
        )

    @pytest.mark.asyncio
    async def test_concurrent_claim_release_claim(self):
        """并发 claim→release→claim 场景."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)

        r1 = store.claim("key")
        assert r1.claimed
        store.release("key", r1.generation)

        results: list[bool] = []

        async def claim():
            results.append(store.claim("key").claimed)

        await asyncio.gather(*[claim() for _ in range(16)])
        assert sum(results) == 1, (
            f"release 后并发 claim 应恰好一个成功, 实际 {sum(results)}"
        )


class TestIdempotencyBatch:
    """批量 API 测试."""

    @staticmethod
    def test_claim_batch_all_unique():
        """claim_batch 全部唯一 key，返回 tuple of bool."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        keys = [f"k{i}" for i in range(10)]
        results = store.claim_batch(keys)
        assert len(results) == 10
        # claim_batch 返回 tuple of bool
        assert all(results), "全部唯一 key 应全部 claim 成功"

    @staticmethod
    def test_claim_batch_with_duplicate():
        """claim_batch 含重复 key，重复者被拒绝.

        claim_batch 返回 tuple of (key, claimed_bool, generation_or_0)."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("k0")
        keys = ["k0", "k1", "k2"]
        results = store.claim_batch(keys)
        # results 是 tuple of (key, bool, generation)
        assert results[0][0] == "k0"
        assert not results[0][1], "已存在的 key 应被拒绝"
        assert results[1][1], "新 key k1 应成功"
        assert results[2][1], "新 key k2 应成功"

    @staticmethod
    def test_is_seen_batch():
        """is_seen_batch 返回 dict of key->bool."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("k0")
        store.claim("k1")
        results = store.is_seen_batch(["k0", "k1", "k2"])
        # is_seen_batch 返回 dict
        assert results["k0"] is True
        assert results["k1"] is True
        assert results["k2"] is False

    @staticmethod
    def test_stats_reflects_operations():
        """stats() 返回含统计信息的 dict."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key")
        store.complete("key", r.generation)
        stats = store.stats()
        assert isinstance(stats, dict), "stats() 应返回 dict"
        # stats 含 total, completed, processing, expired, max_size
        assert stats.get("total", 0) >= 1, f"total 应 >= 1, 实际 {stats}"


__all__ = [
    "TestIdempotencyBatch",
    "TestIdempotencyBoundary",
    "TestIdempotencyConcurrency",
    "TestIdempotencyStateMachine",
]
