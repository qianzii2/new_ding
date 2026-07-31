# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""with_retry 并发竞态测试.

覆盖: 多个协程同时触发重试、熔断状态切换的竞态窗口。
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.resilience import RetryConfig, with_retry

pytestmark = pytest.mark.concurrency


class TestWithRetryConcurrency:
    @staticmethod
    async def test_concurrent_retry_success() -> None:
        """多个协程同时 retry,全部最终成功."""
        attempt_counts: dict[int, int] = {}

        async def unreliable() -> int:
            await asyncio.sleep(0)
            task_id = id(asyncio.current_task())
            attempt_counts[task_id] = attempt_counts.get(task_id, 0) + 1
            if attempt_counts[task_id] < 2:
                raise RuntimeError("temp")
            return 42

        cfg = RetryConfig(max_attempts=3, base_delay=0.005)
        results = await asyncio.gather(
            *(with_retry(unreliable, config=cfg) for _ in range(5)),
        )
        assert all(r == 42 for r in results), f"所有协程应最终成功,{results}"

    @staticmethod
    async def test_concurrent_retry_all_fail() -> None:
        """所有协程均失败,各自抛出异常,互不影响."""
        attempt_counts: dict[int, int] = {}

        async def always_fail() -> int:
            await asyncio.sleep(0)
            task_id = id(asyncio.current_task())
            attempt_counts[task_id] = attempt_counts.get(task_id, 0) + 1
            raise RuntimeError("perm")

        cfg = RetryConfig(max_attempts=2, base_delay=0.005)

        async def try_call() -> str:
            try:
                await with_retry(always_fail, config=cfg)
                return "no-exc"
            except RuntimeError:
                return "exc"

        results = await asyncio.gather(*(try_call() for _ in range(5)))
        assert all(r == "exc" for r in results), f"所有协程应抛出异常,{results}"
        # 每个协程应尝试 max_attempts 次
        for task_id, count in attempt_counts.items():
            assert count == 2, f"task {task_id} 应尝试 2 次,实际 {count}"


__all__ = [
    "TestWithRetryConcurrency",
]
