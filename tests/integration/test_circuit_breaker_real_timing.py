# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CircuitBreaker 真实时序集成测试.

覆盖: Open -> HalfOpen -> Closed 真实超时等待(recovery_timeout 生效)。
"""

from __future__ import annotations

import asyncio

import pytest

pytestmark = pytest.mark.integration

_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
create_circuit_breaker = getattr(_corecore, "create_circuit_breaker", None)
if create_circuit_breaker is None:
    pytest.skip("create_circuit_breaker 不可用", allow_module_level=True)


async def _can_go(cb: object) -> bool:
    """can_proceed 返回 (allowed, reason) 元组, 提取 allowed."""
    result = await cb.can_proceed()
    if isinstance(result, tuple):
        return bool(result[0])
    return bool(result)


class TestCircuitBreakerRealTiming:
    """CircuitBreaker 真实时序转换测试."""

    @staticmethod
    async def test_open_after_repeated_failures() -> None:
        """连续失败后熔断器应切换到 OPEN 状态."""
        cb = create_circuit_breaker(
            name="test-cb-timing",
            failure_threshold=2,
            success_threshold=1,
            recovery_timeout_secs=0.5,
        )

        # 初始状态: 应允许
        assert await _can_go(cb), "初始 CLOSED 应允许"
        await cb.record_failure()
        # 1 次失败仍未熔断
        assert await _can_go(cb), "1 次失败仍未熔断"
        await cb.record_failure()
        # 连续 2 次失败后应熔断
        assert not await _can_go(cb), "连续 2 次失败后应熔断"

    @staticmethod
    async def test_recovery_timeout_transitions() -> None:
        """recovery_timeout 后, can_proceed 应允许探测."""
        cb = create_circuit_breaker(
            name="test-cb-recover",
            failure_threshold=1,
            success_threshold=1,
            recovery_timeout_secs=0.3,
        )

        # 触发 OPEN
        if await _can_go(cb):
            await cb.record_failure()

        # recovery_timeout 后应允许一次探测
        await asyncio.sleep(0.4)
        can_go = await _can_go(cb)
        # 不论 HALF_OPEN 或 CLOSED, 都应允许
        assert can_go, "recovery_timeout 后应允许一次探测"

    @staticmethod
    async def test_state_recovery_to_closed() -> None:
        """探测成功后熔断器应恢复到 CLOSED."""
        cb = create_circuit_breaker(
            name="test-cb-recovered",
            failure_threshold=1,
            success_threshold=1,
            recovery_timeout_secs=0.2,
        )

        # 触发 OPEN
        if await _can_go(cb):
            await cb.record_failure()
        assert not await _can_go(cb), "OPEN 状态应拒绝"

        # 等待并探测
        await asyncio.sleep(0.3)
        if await _can_go(cb):
            await cb.record_success()
        # 探测成功后应恢复 CLOSED
        assert await _can_go(cb), "探测成功后应恢复 CLOSED"


__all__ = [
    "TestCircuitBreakerRealTiming",
]
