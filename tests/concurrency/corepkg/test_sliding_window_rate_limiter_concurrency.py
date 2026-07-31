# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SlidingWindowRateLimiter 并发测试.

覆盖: 多个协程并发 check、滑动窗口时间戳队列的并发 push 边界。
"""

from __future__ import annotations

import asyncio

import pytest

# SlidingWindowRateLimiter 在 corecore 中
_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
create_rate_limiter = getattr(_corecore, "create_rate_limiter", None)
if create_rate_limiter is None:
    pytest.skip("create_rate_limiter 不可用", allow_module_level=True)


pytestmark = pytest.mark.concurrency


@pytest.fixture
def limiter() -> object:
    # corecore.create_rate_limiter 接受 (max_per_window, window_seconds)
    return create_rate_limiter(max_per_window=60, window_seconds=60)


class TestConcurrentRateLimitCheck:
    @staticmethod
    async def test_concurrent_check_all_under_limit(limiter: object) -> None:
        """并发 check,所有请求在限制内均应通过."""
        results = await asyncio.gather(
            *(asyncio.to_thread(limiter.check, "bot", "default") for _ in range(50)),
        )
        # RateLimitResult.allowed 表示是否允许
        allowed = sum(1 for r in results if getattr(r, "allowed", False))
        assert allowed == 50, f"限制内应全部通过,{allowed}/50"

    @staticmethod
    async def test_concurrent_check_exceed_limit() -> None:
        """限制外请求应被拒绝."""
        limiter2 = create_rate_limiter(max_per_window=10, window_seconds=60)
        results = await asyncio.gather(
            *(asyncio.to_thread(limiter2.check, "bot", "default") for _ in range(50)),
        )
        rejected = sum(1 for r in results if not getattr(r, "allowed", False))
        assert rejected > 0, f"超限后应拒绝部分请求,{rejected}/50"


__all__ = [
    "TestConcurrentRateLimitCheck",
]
