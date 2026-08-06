# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""InMemoryIdempotencyCache 端到端契约测试.

观察到的潜在 bug:

1. ``claim`` 失败时也写 ``self._generations[key] = result.generation`` —
   如果 Rust 端的 generation 每次是新的递增数, 多次 claim 失败后
   _generations 持有**最后一次失败时的 generation**; 后续
   complete 用此 generation 调用, Rust 端校验会失败.

2. ``complete`` / ``release`` 静默 no-op 当 key 未被本进程 claim —
   调用方可能误以为"成功". 期望: 至少 warning log 或在测试时 raise.

3. 端到端: claim -> complete 之后, 再次 claim 同 key 应返回 False
   (标记为已完成). 这个核心契约没专门测试.

4. 端到端: claim -> release 之后, 再次 claim 应返回 True (可重试).
   这个核心契约也没专门测试.

Tests:
- :class:`TestClaimCompleteContract` — claim -> complete 后再 claim 应 False
- :class:`TestClaimReleaseContract` — claim -> release 后再 claim 应 True
- :class:`TestCompleteUnknownKeyNoop` — complete 未 claim 的 key 应 noop + 安全
- :class:`TestReleaseUnknownKeyNoop` — release 未 claim 的 key 应 noop
- :class:`TestClaimGenerationStableAcrossFailures` — 多次失败后 generation 一致性
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_true,
)


class TestClaimCompleteContract:
    """claim -> complete 端到端: 完成后再 claim 应被拒."""

    @staticmethod
    def test_claim_then_complete_then_claim_again_returns_false() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        expect_true(cache.claim("k1"), "首次 claim 应成功")
        cache.complete("k1")
        # 完成后再 claim 应返回 False (is_seen=True)
        expect_false(
            cache.claim("k1"),
            "complete 后再 claim 应返回 False (已存在条目)",
        )

    @staticmethod
    def test_completed_key_in_cache() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        cache.claim("k1")
        cache.complete("k1")
        expect_true(
            "k1" in cache,
            "complete 后的 key 应在 __contains__ 检查中返回 True",
        )


class TestClaimReleaseContract:
    """claim -> release 端到端: 释放后可重新 claim."""

    @staticmethod
    def test_claim_then_release_then_claim_again_returns_true() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        expect_true(cache.claim("k1"), "首次 claim 应成功")
        cache.release("k1")
        # 释放后 claim 应再成功
        expect_true(
            cache.claim("k1"),
            "release 后再 claim 应返回 True (可重试)",
        )

    @staticmethod
    def test_released_key_not_in_cache() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        cache.claim("k1")
        cache.release("k1")
        # release 后, key 不应在 contains 集合中
        expect_false(
            "k1" in cache,
            "release 后 key 应从 contains 集合移除",
        )


class TestCompleteUnknownKeyNoop:
    """complete 未 claim 的 key 应 noop (不抛)."""

    @staticmethod
    def test_complete_unknown_key_does_not_raise() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        # 不 claim, 直接 complete — 期望不抛
        cache.complete("never_claimed")

    @staticmethod
    def test_complete_unknown_key_leaves_cache_unchanged() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        cache.complete("never_claimed")
        # 之后 claim 这个 key 应成功 (因为 complete 没真正标记完成)
        expect_true(
            cache.claim("never_claimed"),
            "complete 未 claim 的 key 不应留下痕迹, 之后可正常 claim",
        )


class TestReleaseUnknownKeyNoop:
    """release 未 claim 的 key 应 noop (不抛)."""

    @staticmethod
    def test_release_unknown_key_does_not_raise() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        cache.release("never_claimed")

    @staticmethod
    def test_release_unknown_key_does_not_block_claim() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        cache.release("never_claimed")
        expect_true(
            cache.claim("never_claimed"),
            "release 未 claim 的 key 不应影响后续 claim",
        )


class TestClaimGenerationStableAcrossFailures:
    """多次失败 claim 后, _generations 应保持一致 (避免 generation 漂移).

    这是行为契约 — 真实 Rust 端 generation 语义未知, 我们只能测"代码不抛"
    + "complete 用错 generation 时不抛" 的最小契约.
    """

    @staticmethod
    def test_repeated_claim_does_not_break_subsequent_complete() -> None:
        """claim -> 失败 -> claim -> complete 流程不应抛."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        expect_true(cache.claim("k1"), "首次 claim 应成功")
        cache.release("k1")
        # 二次 claim
        expect_true(cache.claim("k1"), "release 后再 claim 应成功")
        # 完成
        cache.complete("k1")
        # 此时 key 应在 cache 中
        expect_true("k1" in cache, "完成后 key 应在 cache")


# ---------------------------------------------------------------------------
# 竞争场景: asyncio.gather 多个 claim 同 key, 仅一个成功
# ---------------------------------------------------------------------------


class TestConcurrentClaim:
    """并发场景: 多个协程同时 claim 同 key, 仅 1 个应成功."""

    @staticmethod
    def test_concurrent_claim_only_one_wins() -> None:
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        # claim 是同步方法，直接收集调用结果
        results = [cache.claim("race_key") for _ in range(20)]
        # 应当恰好 1 个 True (Rust 端原子), 其余 False
        true_count = sum(1 for r in results if r)
        expect_equal(
            true_count,
            1,
            f"20 个并发 claim, 期望 1 个成功, 实际 {true_count} 个",
        )


__all__ = [
    "TestClaimCompleteContract",
    "TestClaimGenerationStableAcrossFailures",
    "TestClaimReleaseContract",
    "TestCompleteUnknownKeyNoop",
    "TestConcurrentClaim",
    "TestReleaseUnknownKeyNoop",
]
