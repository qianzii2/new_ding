# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""IdempotencyStore 性能基准测试.

覆盖: claim 吞吐、claim_batch 吞吐、TTL 驱逐性能。
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]

_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
create_store = getattr(_corecore, "create_idempotency_store", None)
if create_store is None:
    pytest.skip("create_idempotency_store 不可用", allow_module_level=True)


class TestIdempotencyClaimBenchmark:
    @staticmethod
    def test_claim_single_key(benchmark) -> None:
        store = create_store(max_size=1000, ttl_seconds=60)
        # 每次 claim 新 key
        counter = {"i": 0}

        def claim_one() -> None:
            counter["i"] += 1
            store.claim(f"key-{counter['i']}")

        benchmark(claim_one)
        assert counter["i"] >= 1

    @staticmethod
    def test_claim_many_unique_keys(benchmark) -> None:
        store = create_store(max_size=5000, ttl_seconds=60)
        # 每次迭代使用新 key 集合,避免重复
        counter = {"i": 0}

        def claim_batch_fresh() -> int:
            counter["i"] += 1
            keys = [f"k-{counter['i']}-{j}" for j in range(100)]
            result = store.claim_batch(keys)
            return sum(1 for _, claimed, _ in result if claimed)

        result = benchmark(claim_batch_fresh)
        assert result == 100, f"应全部 claim 成功,实际 {result}"


class TestIdempotencyCompleteBenchmark:
    @staticmethod
    def test_complete_batch(benchmark) -> None:
        store = create_store(max_size=1000, ttl_seconds=60)
        keys = [f"cb-key-{i}" for i in range(50)]
        batch_results = store.claim_batch(keys)
        # batch_results: [(key, claimed, generation), ...]
        complete_pairs = [(k, gen) for k, claimed, gen in batch_results if claimed]
        benchmark(store.complete_batch, complete_pairs)


class TestIdempotencyStatsBenchmark:
    @staticmethod
    def test_stats_after_claims(benchmark) -> None:
        store = create_store(max_size=1000, ttl_seconds=60)
        keys = [f"stats-key-{i}" for i in range(100)]
        store.claim_batch(keys)
        benchmark(store.stats)


__all__ = [
    "TestIdempotencyClaimBenchmark",
    "TestIdempotencyCompleteBenchmark",
    "TestIdempotencyStatsBenchmark",
]
