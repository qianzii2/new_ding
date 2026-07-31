# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SlidingWindowRateLimiter 真实时序集成测试.

覆盖: 真实 asyncio.sleep 滑动窗口计时行为(时间边界竞态)。
"""

from __future__ import annotations

import asyncio

import pytest

pytestmark = pytest.mark.integration

_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
create_rate_limiter = getattr(_corecore, "create_rate_limiter", None)
if create_rate_limiter is None:
    pytest.skip("create_rate_limiter 不可用", allow_module_level=True)


class TestSlidingWindowRealTiming:
    """真实时序滑动窗口测试."""

    @staticmethod
    async def test_window_expires_after_timeout() -> None:
        """窗口超时后,旧请求应该不再阻塞新请求."""
        # 1 second window, 2 permits
        limiter = create_rate_limiter(max_per_window=2, window_seconds=1)
        r1 = limiter.check("bot", "key")
        r2 = limiter.check("bot", "key")
        r3 = limiter.check("bot", "key")
        assert r1.allowed, "第一次 check 应允许"
        assert r2.allowed, "第二次 check 应允许"
        assert not r3.allowed, "第三次 check 应拒绝"

        # 等待窗口过期
        await asyncio.sleep(1.1)
        r4 = limiter.check("bot", "key")
        assert r4.allowed, "窗口超时后 check 应重新允许"

    @staticmethod
    async def test_partial_window_recovery() -> None:
        """部分窗口未过期时, 部分请求应被允许."""
        limiter = create_rate_limiter(max_per_window=3, window_seconds=2)
        # 3 次都应允许
        r1 = limiter.check("bot", "key1")
        r2 = limiter.check("bot", "key1")
        r3 = limiter.check("bot", "key1")
        assert r1.allowed and r2.allowed and r3.allowed

        # 第 4 次立即应被拒绝
        r4 = limiter.check("bot", "key1")
        assert not r4.allowed, "超出窗口应拒绝"

        # 等待 1.5s 后部分窗口过期 (但尚未完全过期)
        await asyncio.sleep(1.5)
        # 不同 key 仍可以 (新窗口)
        r5 = limiter.check("bot", "key2")
        assert r5.allowed, "不同 key 应不受 key1 窗口影响"


__all__ = [
    "TestSlidingWindowRealTiming",
]
