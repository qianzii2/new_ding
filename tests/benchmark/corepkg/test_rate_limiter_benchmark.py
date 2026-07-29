# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""RateLimiter 性能基准测试.

覆盖: SlidingWindowRateLimiter / TokenBucket 吞吐对比, check 速度。
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]

_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
create_rate_limiter = getattr(_corecore, "create_rate_limiter", None)
create_token_bucket = getattr(_corecore, "create_token_bucket", None)


class TestSlidingWindowBenchmark:
    @staticmethod
    def test_check_single(benchmark) -> None:
        if create_rate_limiter is None:
            pytest.skip("create_rate_limiter 不可用")
        limiter = create_rate_limiter(max_per_window=1000, window_seconds=60)
        benchmark(limiter.check, "bot", "default")

    @staticmethod
    def test_check_different_keys(benchmark) -> None:
        if create_rate_limiter is None:
            pytest.skip("create_rate_limiter 不可用")
        limiter = create_rate_limiter(max_per_window=10000, window_seconds=60)
        counter = {"i": 0}

        def check_one() -> bool:
            counter["i"] += 1
            result = limiter.check("bot", f"key-{counter['i']}")
            return result.allowed

        benchmark(check_one)


class TestTokenBucketBenchmark:
    @staticmethod
    def test_token_bucket_check(benchmark) -> None:
        if create_token_bucket is None:
            pytest.skip("create_token_bucket 不可用")
        bucket = create_token_bucket(rate=1000.0, capacity=100000)
        # benchmark 不会 assert, 只关心吞吐
        benchmark(bucket.check, "bot", "default")


__all__ = [
    "TestSlidingWindowBenchmark",
    "TestTokenBucketBenchmark",
]
