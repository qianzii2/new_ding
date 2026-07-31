# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""IdempotencyStore 并发安全测试.

覆盖: InMemoryIdempotencyCache.claim 并发竞争、claim_batch 并发安全。
"""

from __future__ import annotations

import asyncio

import pytest

# corecore 是 InMemoryIdempotencyCache 的必需依赖
pytest.importorskip("corecore")
from corepkg.runtime.idempotency import InMemoryIdempotencyCache

pytestmark = pytest.mark.concurrency


@pytest.fixture
def cache() -> InMemoryIdempotencyCache:
    return InMemoryIdempotencyCache(max_size=1000, ttl_s=60)


class TestConcurrentClaim:
    @staticmethod
    async def test_concurrent_claim_same_key_only_one_wins(cache: InMemoryIdempotencyCache) -> None:
        """同一 key 并发 claim,只有一个成功."""
        results = await asyncio.gather(
            *(asyncio.to_thread(cache.claim, "same-key") for _ in range(50)),
        )
        successes = sum(1 for r in results if r)
        assert successes == 1, f"同一 key 只能 claim 成功 1 次,实际 {successes} 次"

    @staticmethod
    async def test_concurrent_claim_different_keys_all_succeed(
        cache: InMemoryIdempotencyCache,
    ) -> None:
        """不同 key 并发 claim,全部成功."""
        keys = [f"key-{i}" for i in range(50)]
        results = await asyncio.gather(*(asyncio.to_thread(cache.claim, k) for k in keys))
        successes = sum(1 for r in results if r)
        assert successes == 50, f"不同 key 应全部成功,实际 {successes} 次"

    @staticmethod
    async def test_concurrent_claim_and_complete(cache: InMemoryIdempotencyCache) -> None:
        """Claim 后立即 complete,并发时保持正确."""
        key = "complete-key"

        async def claim_and_complete() -> bool:
            await asyncio.sleep(0)
            if cache.claim(key):
                cache.complete(key)
                return True
            return False

        results = await asyncio.gather(*(claim_and_complete() for _ in range(20)))
        successes = sum(1 for r in results if r)
        assert successes == 1, f"complete 后应只有 1 次成功,实际 {successes}"

    @staticmethod
    async def test_concurrent_claim_release_reclaim(cache: InMemoryIdempotencyCache) -> None:
        """Claim -> release -> reclaim 循环,并发安全."""
        key = "release-key"

        async def cycle() -> bool:
            await asyncio.sleep(0)
            if cache.claim(key):
                cache.release(key)
                return True
            return False

        results = await asyncio.gather(*(cycle() for _ in range(20)))
        successes = sum(1 for r in results if r)
        assert successes == 20, f"release 后可重新 claim,{successes} 次全部成功"


class TestConcurrentClaimBatch:
    @staticmethod
    async def test_claim_batch_concurrent(cache: InMemoryIdempotencyCache) -> None:
        """多个协程同时调用 claim_batch, 不同 keys 各自独立."""
        keys_a = [f"a-key-{i}" for i in range(20)]
        keys_b = [f"b-key-{i}" for i in range(20)]

        async def batch_claim(keys: list[str]) -> int:
            await asyncio.sleep(0)
            results = cache._store.claim_batch(keys)
            return sum(1 for _, claimed, _ in results if claimed)

        total_claimed = await asyncio.gather(batch_claim(keys_a), batch_claim(keys_b))
        assert total_claimed[0] == 20, f"第一批 claim_batch 应全部成功,{total_claimed}"
        assert total_claimed[1] == 20, f"第二批 claim_batch 应全部成功,{total_claimed}"

    @staticmethod
    async def test_claim_batch_deduplication(cache: InMemoryIdempotencyCache) -> None:
        """同一批内重复 key 只能 claim 成功一次."""
        keys = ["dup-key", "dup-key", "unique-key"]
        results = cache._store.claim_batch(keys)
        # claimed 集合应为 2 个 (1 dup 失败, 1 dup 成功, 1 unique 成功)
        claimed_count = sum(1 for _, c, _ in results if c)
        assert claimed_count == 2, (
            f"同批中 dup-key 只成功 1 次,unique-key 1 次,共 2 次;实际 {claimed_count}"
        )


class TestConcurrentMixed:
    @staticmethod
    async def test_concurrent_claim_and_len(cache: InMemoryIdempotencyCache) -> None:
        """Claim 与 len() 并发,不应崩溃."""
        await asyncio.gather(
            *(asyncio.to_thread(cache.claim, f"key-{i}") for i in range(100)),
            *(asyncio.to_thread(lambda: cache.__len__()) for _ in range(50)),
        )
        assert len(cache) > 0

    @staticmethod
    async def test_concurrent_claim_and_is_seen(cache: InMemoryIdempotencyCache) -> None:
        """Claim 与 is_seen 并发,不应崩溃."""
        key = "seen-key"
        cache.claim(key)
        await asyncio.gather(
            asyncio.to_thread(cache.__contains__, key),
            asyncio.to_thread(cache.claim, key),
        )
        assert key in cache


__all__ = [
    "TestConcurrentClaim",
    "TestConcurrentClaimBatch",
    "TestConcurrentMixed",
]
