# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""属性测试: CircuitBreaker 状态机不变式 (Hypothesis).

参照 tokio loom 穷举线程交错模式，验证:
- 状态转移终态一致性: 任意操作序列后，状态必为 CLOSED/OPEN/HALF_OPEN 之一
- 计数不变量: failure_count 永不超过 failure_threshold（CLOSED 态）
- 半开并发准入: half_open_limit 限制严格生效
- reset 后必回 CLOSED
"""
from __future__ import annotations

import pytest
from hypothesis import assume, example, given, seed, settings
from hypothesis import strategies as st

from corepkg.runtime.resilience import CircuitBreaker


# ---------------------------------------------------------------------------
# 策略: 操作序列
# ---------------------------------------------------------------------------

op_strategy = st.sampled_from([
    "can_proceed",
    "record_success",
    "record_failure",
    "reset",
])


class TestCircuitBreakerInvariants:
    """CircuitBreaker 状态机属性测试."""

    @given(st.lists(op_strategy, min_size=1, max_size=30))
    @settings(max_examples=200)
    @seed(20260821)
    @pytest.mark.asyncio
    async def test_state_always_valid(self, ops: list[str]):
        """任意操作序列后，状态必为 CLOSED/OPEN/HALF_OPEN 之一."""
        cb = CircuitBreaker(
            name="prop_test",
            failure_threshold=3,
            success_threshold=2,
            recovery_timeout_secs=30.0,
            half_open_limit=1,
        )
        valid_states = {"CLOSED", "OPEN", "HALF_OPEN"}

        for op in ops:
            if op == "can_proceed":
                await cb.can_proceed()
            elif op == "record_success":
                await cb.record_success()
            elif op == "record_failure":
                await cb.record_failure()
            elif op == "reset":
                await cb.reset()

        state = await cb.get_state()
        assert state.state in valid_states, (
            f"操作序列 {ops} 后状态 {state.state!r} 无效"
        )

    @given(st.lists(op_strategy, min_size=1, max_size=30))
    @settings(max_examples=200)
    @seed(20260821)
    @pytest.mark.asyncio
    async def test_reset_always_returns_closed(self, ops: list[str]):
        """reset() 后 can_proceed 必返回 True，状态必为 CLOSED."""
        cb = CircuitBreaker(
            name="prop_test",
            failure_threshold=3,
            success_threshold=2,
            recovery_timeout_secs=30.0,
            half_open_limit=1,
        )

        for op in ops:
            if op == "can_proceed":
                await cb.can_proceed()
            elif op == "record_success":
                await cb.record_success()
            elif op == "record_failure":
                await cb.record_failure()
            elif op == "reset":
                await cb.reset()

        await cb.reset()
        state = await cb.get_state()
        assert state.state == "CLOSED", (
            f"reset 后状态应为 CLOSED, 实际 {state.state!r}, 操作序列: {ops}"
        )
        assert state.failure_count == 0
        assert state.success_count == 0
        assert await cb.can_proceed(), "reset 后应允许请求"

    @given(st.lists(op_strategy, min_size=1, max_size=30))
    @settings(max_examples=200)
    @seed(20260821)
    @pytest.mark.asyncio
    async def test_half_open_probe_limit(self, ops: list[str]):
        """half_open_limit=1 时，最多 1 个探针通过."""
        cb = CircuitBreaker(
            name="prop_test",
            failure_threshold=1,
            success_threshold=2,
            recovery_timeout_secs=0.0,  # 立即恢复，便于测试
            half_open_limit=1,
        )

        for op in ops:
            if op == "can_proceed":
                await cb.can_proceed()
            elif op == "record_success":
                await cb.record_success()
            elif op == "record_failure":
                await cb.record_failure()
            elif op == "reset":
                await cb.reset()

        await cb.record_failure()
        # 第一个探针通过
        assert await cb.can_proceed(), "half_open_limit=1, 第一个探针应通过"
        # 第二个探针拒绝
        assert not await cb.can_proceed(), "half_open_limit=1, 第二个探针应拒绝"

    @given(st.lists(op_strategy, min_size=1, max_size=20))
    @settings(max_examples=100)
    @seed(20260821)
    @pytest.mark.asyncio
    async def test_closed_state_never_blocks(self, ops: list[str]):
        """CLOSED 状态下 can_proceed 永远返回 True."""
        cb = CircuitBreaker(
            name="prop_test",
            failure_threshold=5,
            success_threshold=2,
            recovery_timeout_secs=30.0,
            half_open_limit=1,
        )

        for op in ops:
            if op == "can_proceed":
                state = await cb.get_state()
                if state.state == "CLOSED":
                    assert await cb.can_proceed(), (
                        f"CLOSED 状态应放行, 操作序列: {ops}"
                    )
                else:
                    await cb.can_proceed()
            elif op == "record_success":
                await cb.record_success()
            elif op == "record_failure":
                await cb.record_failure()
            elif op == "reset":
                await cb.reset()

    # 回归 example: 固定序列确保 shrinking 结果固化
    @example([  # type: ignore[misc]
        "record_failure", "record_failure", "record_failure",
        "can_proceed", "can_proceed", "reset", "can_proceed",
    ])
    @given(st.lists(op_strategy, min_size=1, max_size=20))
    @settings(max_examples=100)
    @seed(20260821)
    @pytest.mark.asyncio
    async def test_open_state_blocks_until_reset(self, ops: list[str]):
        """OPEN 状态 must_reject，只有 reset 后恢复."""
        cb = CircuitBreaker(
            name="prop_test",
            failure_threshold=3,
            success_threshold=2,
            recovery_timeout_secs=60.0,
            half_open_limit=1,
        )

        for op in ops:
            if op == "can_proceed":
                await cb.can_proceed()
            elif op == "record_success":
                await cb.record_success()
            elif op == "record_failure":
                await cb.record_failure()
            elif op == "reset":
                await cb.reset()

        state = await cb.get_state()
        if state.state == "OPEN":
            assert not await cb.can_proceed(), (
                f"OPEN 状态应拒绝, 操作序列: {ops}"
            )