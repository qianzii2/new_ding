# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: IdempotencyStore — 每个 #[pymethod] 至少一条 Python 侧测试。

参照 pydantic-core 模式: Python 直接 import 真实 corecore，不 mock。
"""
from __future__ import annotations

import pytest
from corecore import create_idempotency_store


class TestIdempotencyStoreFFIConstruct:
    """构造校验: 参照 pydantic-core 每个 #[pymethod] 至少一条 Python 测试."""

    def test_construct_valid(self):
        """合法构造: max_size=100, ttl_seconds=3600."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        assert store.max_size() == 100
        assert store.len() == 0
        assert store.is_empty()

    def test_construct_defaults(self):
        """默认构造: max_size=10000, ttl=3600."""
        store = create_idempotency_store()
        assert store.max_size() == 10000

    def test_construct_zero_max_size_rejected(self):
        """max_size=0 被拒绝."""
        with pytest.raises(ValueError, match="max_size"):
            create_idempotency_store(max_size=0)


class TestIdempotencyStoreFFIClaim:
    """claim() 返回值契约: 每个字段精确断言."""

    def test_claim_new_key_succeeds(self):
        """新 key claim 成功, 返回 ClaimResult 各字段."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        result = store.claim("key1")
        assert result.claimed is True
        assert result.already_exists is False
        assert result.was_completed is False
        assert result.generation > 0

    def test_claim_duplicate_rejected(self):
        """重复 claim 同一 key, already_exists=True."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("shared")
        result = store.claim("shared")
        assert result.claimed is False
        assert result.already_exists is True
        assert result.was_completed is False

    def test_claim_after_complete_rejected(self):
        """complete 后 claim, was_completed=True."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key1")
        store.complete("key1", r.generation)
        result = store.claim("key1")
        assert result.claimed is False
        assert result.was_completed is True


class TestIdempotencyStoreFFIComplete:
    """complete() 返回值与 generation fence."""

    def test_complete_with_correct_generation(self):
        """正确 generation 完成."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key1")
        assert store.complete("key1", r.generation) is True

    def test_complete_wrong_generation_rejected(self):
        """错误 generation 被拒绝 (fence)."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key1")
        assert store.complete("key1", r.generation + 999) is False

    def test_complete_nonexistent_noop(self):
        """不存在 key 的 complete 返回 False."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        assert store.complete("ghost", 1) is False


class TestIdempotencyStoreFFIRelease:
    """release() 行为."""

    def test_release_then_reclaim(self):
        """release 后可以重新 claim, generation 递增."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key1")
        store.release("key1", r.generation)
        r2 = store.claim("key1")
        assert r2.claimed is True
        assert r2.generation > r.generation

    def test_release_wrong_generation_ignored(self):
        """错误 generation 的 release 被静默忽略."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key1")
        store.release("key1", r.generation + 999)
        assert store.is_seen("key1")

    def test_release_nonexistent_noop(self):
        """不存在 key 的 release 不抛异常."""
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.release("ghost", 1)  # should not raise


class TestIdempotencyStoreFFIQuery:
    """is_seen / is_completed / is_processing 查询 API."""

    def test_is_seen(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        assert not store.is_seen("key1")
        store.claim("key1")
        assert store.is_seen("key1")

    def test_is_completed(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r = store.claim("key1")
        assert not store.is_completed("key1")
        store.complete("key1", r.generation)
        assert store.is_completed("key1")

    def test_is_processing(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        assert not store.is_processing("key1")
        store.claim("key1")
        assert store.is_processing("key1")


class TestIdempotencyStoreFFIBatch:
    """批量 API: claim_batch / complete_batch / release_batch / is_seen_batch."""

    def test_claim_batch(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        results = store.claim_batch(["a", "b", "c"])
        assert len(results) == 3
        for _key, claimed, gen in results:
            assert claimed is True
            assert gen > 0

    def test_claim_batch_duplicate_rejected(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("a")
        results = store.claim_batch(["a", "b"])
        key_a, claimed_a, _ = results[0]
        assert key_a == "a"
        assert claimed_a is False
        key_b, claimed_b, _ = results[1]
        assert key_b == "b"
        assert claimed_b is True

    def test_complete_batch(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r1 = store.claim("a")
        r2 = store.claim("b")
        count = store.complete_batch([
            ("a", r1.generation),
            ("b", r2.generation),
            ("c", 999),
        ])
        assert count == 2
        assert store.is_completed("a")
        assert store.is_completed("b")

    def test_release_batch(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        r1 = store.claim("a")
        r2 = store.claim("b")
        store.release_batch([("a", r1.generation), ("b", r2.generation)])
        assert store.len() == 0

    def test_is_seen_batch(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("a")
        store.claim("b")
        results = store.is_seen_batch(["a", "b", "c"])
        assert results["a"] is True
        assert results["b"] is True
        assert results["c"] is False


class TestIdempotencyStoreFFIStats:
    """stats / force_cleanup / len / clear."""

    def test_len_and_clear(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("a")
        store.claim("b")
        assert store.len() == 2
        store.clear()
        assert store.len() == 0

    def test_stats(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        store.claim("a")
        store.claim("b")
        r = store.claim("c")
        store.complete("c", r.generation)
        stats = store.stats()
        assert stats["total"] >= 3
        assert stats["completed"] >= 1

    def test_force_cleanup(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=0)
        store.claim("a")
        store.claim("b")
        assert store.len() == 2
        store.force_cleanup()
        assert store.len() == 0


class TestIdempotencyStoreFFITTL:
    """TTL 过期行为."""

    def test_ttl_expired_allows_reclaim(self):
        """ttl=0 时立即过期, 可重新 claim."""
        store = create_idempotency_store(max_size=100, ttl_seconds=0)
        r = store.claim("key1")
        assert r.claimed is True
        r2 = store.claim("key1")
        assert r2.claimed is True
        assert r2.generation > r.generation


class TestIdempotencyStoreFFIEdge:
    """边界值: 特殊字符、空 key、长 key."""

    def test_empty_key(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        result = store.claim("")
        assert result.claimed is True

    def test_special_chars_key(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        result = store.claim("key:with/special@chars#!")
        assert result.claimed is True

    def test_unicode_key(self):
        store = create_idempotency_store(max_size=100, ttl_seconds=3600)
        result = store.claim("订单-12345-中文")
        assert result.claimed is True

    def test_small_capacity(self):
        store = create_idempotency_store(max_size=1, ttl_seconds=3600)
        store.claim("a")
        assert store.len() == 1