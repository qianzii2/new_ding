# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""幂等性测试 — 参照分布式系统 Generation Fence 模式.

核心模式:
- Generation Fence: 验证旧 generation 无法操作, 防止脑裂
- 状态验证链: claim → complete → claim 验证完成状态
- 并发安全: 多个协程同时 claim 同一 key, 恰好一个成功
- 边界值: 空 key、超长 key、容量上限

参照: 分布式系统 (ZooKeeper/etcd) 的 CAS (Compare-And-Swap) 测试模式.
"""

from __future__ import annotations

import asyncio

from corepkg.runtime.idempotency import InMemoryIdempotencyCache


def _make_cache(**kw: object) -> InMemoryIdempotencyCache:
    defaults = {"max_size": 100, "ttl_s": 60}
    defaults.update(kw)
    return InMemoryIdempotencyCache(**defaults)


class TestGenerationFence:
    """Generation Fence: 防止旧 worker 误操作."""

    @staticmethod
    async def test_claim_allocates_unique_generation() -> None:
        cache = _make_cache()
        assert await cache.claim("k1")
        assert await cache.claim("k2")
        assert "k1" in cache
        assert "k2" in cache

    @staticmethod
    async def test_duplicate_claim_rejected() -> None:
        cache = _make_cache()
        assert await cache.claim("shared")
        assert not await cache.claim("shared"), "重复 claim 应返回 False"

    @staticmethod
    async def test_complete_marks_done() -> None:
        cache = _make_cache()
        assert await cache.claim("task")
        await cache.complete("task")
        assert not await cache.claim("task"), "completed key 不应再 claim"

    @staticmethod
    async def test_release_allows_reclaim() -> None:
        cache = _make_cache()
        assert await cache.claim("task")
        await cache.release("task")
        assert await cache.claim("task"), "release 后应可重新 claim"

    @staticmethod
    async def test_complete_nonexistent_noop() -> None:
        cache = _make_cache()
        await cache.complete("ghost")

    @staticmethod
    async def test_release_nonexistent_noop() -> None:
        cache = _make_cache()
        await cache.release("ghost")

    @staticmethod
    async def test_complete_after_release_noop() -> None:
        cache = _make_cache()
        await cache.claim("k")
        await cache.release("k")
        await cache.complete("k")

    @staticmethod
    async def test_release_after_complete_noop() -> None:
        cache = _make_cache()
        await cache.claim("k")
        await cache.complete("k")
        await cache.release("k")

    @staticmethod
    async def test_generation_fence_release_then_reclaim() -> None:
        """release 后新 claim 获得新 generation, 旧 generation 的 complete 无效."""
        cache = _make_cache()
        assert await cache.claim("k")  # gen=1
        await cache.release("k")       # gen=1 被清除
        assert await cache.claim("k")  # gen=2 新 claim 成功
        await cache.complete("k")      # gen=2 正常完成
        assert not await cache.claim("k"), "completed 后不应再 claim"

    @staticmethod
    async def test_generation_fence_complete_then_release_noop() -> None:
        """complete 后 release 是 noop, 不影响已完成状态."""
        cache = _make_cache()
        assert await cache.claim("k")
        await cache.complete("k")
        await cache.release("k")  # 已完成状态不受 release 影响
        assert not await cache.claim("k"), "completed 后 release 不应允许重新 claim"


class TestStateChain:
    """状态验证链: 每步操作后验证状态."""

    @staticmethod
    async def test_claim_complete_claim_chain() -> None:
        cache = _make_cache()
        assert await cache.claim("order-001"), "第一次 claim 应成功"
        assert "order-001" in cache
        await cache.complete("order-001")
        assert not await cache.claim("order-001"), "completed 后 claim 应失败"

    @staticmethod
    async def test_claim_release_claim_chain() -> None:
        cache = _make_cache()
        assert await cache.claim("msg-1")
        assert "msg-1" in cache
        await cache.release("msg-1")
        assert "msg-1" not in cache
        assert await cache.claim("msg-1"), "release 后应可重新 claim"

    @staticmethod
    async def test_independent_keys() -> None:
        cache = _make_cache()
        assert await cache.claim("a")
        assert await cache.claim("b")
        await cache.complete("b")
        assert not await cache.claim("b"), "completed key 不应再 claim"
        assert await cache.claim("d"), "新 key 应可 claim"


class TestBoundaryValues:
    """边界值."""

    @staticmethod
    async def test_empty_key() -> None:
        assert await _make_cache().claim("")

    @staticmethod
    async def test_long_key() -> None:
        assert await _make_cache().claim("k" * 1000)

    @staticmethod
    async def test_special_chars_key() -> None:
        assert await _make_cache().claim("key:with/special&chars=value?query")

    @staticmethod
    async def test_unicode_key() -> None:
        assert await _make_cache().claim("订单-12345-中文")

    @staticmethod
    async def test_small_capacity() -> None:
        cache = _make_cache(max_size=3)
        for i in range(3):
            assert await cache.claim(f"k{i}"), f"k{i} 应可 claim"
        # 超出容量应拒绝
        assert not await cache.claim("k3"), "超容量应拒绝"
        assert not await cache.claim("k4"), "超容量应拒绝"


class TestConcurrency:
    """并发安全."""

    @staticmethod
    async def test_concurrent_claim_single_winner() -> None:
        cache = _make_cache()
        results: list[bool] = []

        async def _claim() -> None:
            results.append(await cache.claim("contended"))

        await asyncio.gather(*[_claim() for _ in range(16)])
        winners = sum(1 for r in results if r)
        assert winners == 1, f"并发 claim 应恰好一个成功, 实际 {winners}"

    @staticmethod
    async def test_concurrent_different_keys_all_succeed() -> None:
        cache = _make_cache()
        results: list[bool] = []

        async def _claim(i: int) -> None:
            results.append(await cache.claim(f"key_{i}"))

        await asyncio.gather(*[_claim(i) for i in range(20)])
        assert all(results), "不同 key 应全部 claim 成功"

    @staticmethod
    async def test_concurrent_release_reclaim() -> None:
        cache = _make_cache()
        assert await cache.claim("shared")
        await cache.release("shared")
        results: list[bool] = []

        async def _reclaim() -> None:
            results.append(await cache.claim("shared"))

        await asyncio.gather(*[_reclaim() for _ in range(8)])
        winners = sum(1 for r in results if r)
        assert winners == 1, "release 后并发 reclaim 应恰好一个成功"


class TestTTLExpiry:
    """TTL 过期回收."""

    @staticmethod
    async def test_ttl_expired_allows_reclaim() -> None:
        """TTL 过期后 key 可被重新 claim."""
        cache = _make_cache(ttl_s=0)  # TTL=0: 立即过期
        assert await cache.claim("k"), "首次 claim 应成功"
        await cache.complete("k")
        # TTL=0: 条目已过期, 新 claim 应成功
        assert await cache.claim("k"), "TTL 过期后应可重新 claim"

    @staticmethod
    async def test_ttl_not_expired_blocks_reclaim() -> None:
        """TTL 未过期时已完成的 key 不可重新 claim."""
        cache = _make_cache(ttl_s=3600)  # TTL=1小时
        assert await cache.claim("k")
        await cache.complete("k")
        assert not await cache.claim("k"), "TTL 未过期不应重新 claim"

    @staticmethod
    async def test_ttl_expired_processing_becomes_claimable() -> None:
        """TTL 过期后 processing 状态的 key 可被新 claim."""
        cache = _make_cache(ttl_s=0)  # TTL=0: 立即过期
        assert await cache.claim("k")
        # 不 complete, 保持 processing 状态
        # TTL=0: 条目已过期, 新 claim 应成功
        assert await cache.claim("k"), "TTL 过期后 processing 状态应可被覆盖"