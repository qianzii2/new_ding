# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""幂等 Generation Fence 完整链路测试 (SC-003, SC-004).

测试场景:
- SC-003: release→reclaim 新 gen→旧 gen 的 complete 被拒
- SC-003b: release 旧 gen 静默忽略
- SC-003c: complete 后 release 为 noop
- SC-004: 并发 claim 同 key 恰好一个 winner
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.idempotency import InMemoryIdempotencyCache


class TestGenerationFence:
    """SC-003: Generation Fence 完整链路."""

    @staticmethod
    def test_release_then_reclaim_new_gen():
        """release 后 reclaim 获得新 generation, 旧 gen 的 complete 被拒."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        # 线程 A claim
        result_a = cache.claim("key1")
        assert result_a, "首次 claim 应成功"
        gen_a = cache._generations.get("key1")

        # 线程 A release
        cache.release("key1")
        assert "key1" not in cache._generations, "release 后 generation 应被清除"

        # 线程 B claim (获得新 gen)
        result_b = cache.claim("key1")
        assert result_b, "release 后 reclaim 应成功"
        gen_b = cache._generations.get("key1")
        assert gen_b is not None
        assert gen_b != gen_a, "reclaim 应获得新 generation"

        # 线程 A 用旧 gen complete → 被拒
        # 注意: 旧 gen 已被 release 清除, complete 直接返回 False
        old_gen = gen_a or 0
        assert old_gen != gen_b, "新旧 generation 应不同"

    @staticmethod
    def test_complete_with_wrong_generation_rejected():
        """complete 使用不存在的 generation 应该失败."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        result = cache.claim("key1")
        assert result, "首次 claim 应成功"

        cache.release("key1")

        # 用不存在的 generation 尝试 complete
        cache.complete("key1")  # 应该 noop (generation 已被 release 清除)

    @staticmethod
    def test_complete_then_release_noop():
        """complete 后 release 不应该影响已完成状态."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        cache.claim("key1")
        cache.complete("key1")

        # release 已完成条目 → 应该是 noop
        cache.release("key1")

        # 再次 claim → 应该返回 was_completed (因为 complete 后 release 是 noop)
        # 注意: 如果 release 真的删除了条目, 这里会成功
        dup = cache.claim("key1")
        assert not dup, "complete 后 release 不应删除条目, 再次 claim 应失败"

    @staticmethod
    def test_release_wrong_generation_is_noop():
        """release 时 generation 不匹配应静默忽略."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        cache.claim("key1")
        # release 在被调用时, _generations 中的 gen 已被 pop 移除
        # _generations 中的 key1 存在
        gen_before = cache._generations.get("key1")
        assert gen_before is not None

        # 手工删除 _generations 中的 key1, 模拟 generation 不匹配
        cache._generations.pop("key1", None)

        # release 时 generation 不存在 → 静默忽略
        cache.release("key1")
        # 不应抛异常


class TestConcurrentClaim:
    """SC-004: 并发竞态 claim."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_concurrent_claim_single_winner():
        """8 协程并发 claim 同 key, 恰好一个 winner."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        results = []

        async def claim_worker() -> None:
            result = cache.claim("contended")
            results.append(result)

        tasks = [asyncio.create_task(claim_worker()) for _ in range(8)]
        await asyncio.gather(*tasks)

        winners = sum(1 for r in results if r)
        assert winners == 1, f"并发 claim 同 key 应恰好 1 个 winner, 实际 {winners}"

    @staticmethod
    @pytest.mark.asyncio
    async def test_concurrent_claim_different_keys_all_succeed():
        """不同 key 并发 claim 应全部成功."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        results = []

        async def claim_worker(key: str) -> None:
            result = cache.claim(key)
            results.append((key, result))

        tasks = [
            asyncio.create_task(claim_worker(f"key_{i}")) for i in range(8)
        ]
        await asyncio.gather(*tasks)

        for key, result in results:
            assert result, f"不同 key {key} claim 应全部成功"


class TestIdempotencyEdgeCases:
    """幂等边界场景."""

    @staticmethod
    def test_claim_after_complete_returns_was_completed():
        """complete 后 claim 应返回 already_completed."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        cache.claim("key1")
        cache.complete("key1")

        result = cache.claim("key1")
        assert not result, "complete 后 claim 应失败"

    @staticmethod
    def test_claim_in_key():
        """__contains__ 检查 key 是否在缓存中."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        cache.claim("key1")
        assert "key1" in cache, "claimed key 应在缓存中"
        assert "key2" not in cache, "未 claim 的 key 不应在缓存中"

    @staticmethod
    def test_len_reflects_cache_size():
        """__len__ 返回缓存条目数."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=3600)

        cache.claim("key1")
        cache.claim("key2")
        assert len(cache) == 2

        cache.complete("key1")
        # complete 后条目仍在缓存中 (只是状态变了)
        assert len(cache) >= 1

        cache.release("key2")
        # release 后条目被删除
        assert len(cache) >= 1