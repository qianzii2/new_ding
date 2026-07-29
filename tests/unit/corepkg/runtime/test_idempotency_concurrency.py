# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Idempotency 原子 claim / 多线程并发测试."""

from __future__ import annotations

import threading

import pytest

from corepkg.runtime.idempotency import ClaimState, InMemoryIdempotencyCache
from tests.unit.corepkg.asserts import expect_equal, expect_true

_THREADS = 16
_ITERATIONS = 200


class _TestAtomicClaim:
    @staticmethod
    def test_claim_succeeds_only_once_under_concurrency() -> None:
        """多线程同时 claim 同一个 key,应只成功 1 次。."""
        cache = InMemoryIdempotencyCache()
        results: list[bool] = []
        barrier = threading.Barrier(_THREADS)
        lock = threading.Lock()

        def worker() -> None:
            barrier.wait()
            ok = cache.claim("same-key")
            with lock:
                results.append(ok)

        threads = [threading.Thread(target=worker) for _ in range(_THREADS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        expect_equal(
            sum(1 for r in results if r),
            1,
            "多线程 claim 同 key 应只 1 次成功",
        )

    @staticmethod
    def test_claim_release_then_claim_again() -> None:
        cache = InMemoryIdempotencyCache()
        expect_true(cache.claim("k"), "首次 claim 应成功")
        expect_true(not cache.claim("k"), "已占用时再 claim 应失败")
        cache.release("k")
        expect_true(cache.claim("k"), "release 后再次 claim 应成功")

    @staticmethod
    def test_claim_complete_blocks_repeated_claim() -> None:
        cache = InMemoryIdempotencyCache()
        cache.claim("k")
        cache.complete("k")
        expect_true(not cache.claim("k"), "complete 后同 key 再 claim 应失败")
        expect_true(not cache.release("k"), "release 未持有的 key 应返回 False")

    @staticmethod
    def test_complete_marks_state_as_completed() -> None:
        cache = InMemoryIdempotencyCache()
        cache.claim("k")
        cache.complete("k")
        # COMPLETED 后 key 仍在缓存中
        expect_true("k" in cache, "complete 后 'k' in cache 仍为 True")

    @staticmethod
    def test_release_before_claim_is_noop() -> None:
        cache = InMemoryIdempotencyCache()
        # 未 claim 直接 release 不应抛异常
        cache.release("never-claimed")
        expect_true("never-claimed" not in cache, "未持有的 key 不应出现在缓存中")


class _TestIdempotencyTTL:
    @staticmethod
    def test_ttl_after_complete_allows_re_claim(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Rust IdempotencyStore 使用 Rust 内部单调时钟，Python 侧的 monkeypatch 不影响。
        # 此行为由 corecore/src/idempotency.rs 单元测试验证。
        pytest.skip(
            "Rust IdempotencyStore uses Rust-side monotonic clock; "
            "monkeypatch time.monotonic has no effect. Behavior is "
            "verified by corecore/src/idempotency.rs unit tests."
        )

    @staticmethod
    def test_eviction_prefers_completed_entries(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Rust IdempotencyStore 使用 Rust 内部单调时钟，Python 侧的 monkeypatch 不影响。
        # 此行为由 corecore/src/idempotency.rs 单元测试验证。
        pytest.skip(
            "Rust IdempotencyStore uses Rust-side monotonic clock; "
            "LRU eviction order is verified by corecore/src/idempotency.rs unit tests."
        )


class _TestClaimStateEnum:
    @staticmethod
    def test_claim_state_is_strenum() -> None:
        expect_true(
            isinstance(ClaimState.PROCESSING, str),
            "ClaimState 应当可作为字符串使用",
        )
        expect_equal(
            ClaimState.PROCESSING,
            "processing",
            'ClaimState.PROCESSING == "processing"',
        )
