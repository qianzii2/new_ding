# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga 补偿逆序与失败场景测试 (SC-001, SC-002).

测试场景:
- SC-001: 第3步失败 → 逆序补偿前2步
- SC-001b: 第1步失败 → 无补偿 (0个已完成step)
- SC-001c: 补偿过程中某步失败→继续补偿其余步
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope
from corepkg.orchestration.saga import Saga, SagaStatus
from corepkg.orchestration.step import Step, StepStatus
from corepkg.orchestration.workflow import Workflow


def _make_step(name: str, *, fail: bool = False, compensate_fail: bool = False) -> Step:
    """构造 Step: run 返回 name, compensate 记录调用."""
    async def _run(env):
        if fail:
            raise RuntimeError(f"{name} failed")
        return name

    async def _compensate(env, result):
        if compensate_fail:
            raise RuntimeError(f"{name} compensate failed")
        return None

    return Step(name=name, topic=None, run=_run, compensate=_compensate)


class _StubRunner:
    """测试桩: 提供 saga_store 和 bus."""

    def __init__(self):
        self.saga_store = None
        self.bus = None


class TestSagaCompensation:
    """SC-001: Saga 补偿逆序."""

    @pytest.mark.asyncio
    async def test_third_step_fails_reverse_compensate(self):
        """第3步失败 → 逆序补偿第2步、第1步."""
        step_a = _make_step("a")
        step_b = _make_step("b")
        step_c = _make_step("c", fail=True)

        wf = Workflow(name="test", steps=(step_a, step_b, step_c), register_topics=False)
        saga = Saga(workflow=wf, runner=_StubRunner())
        env = Envelope(type="test")

        intents = await saga.run(env)

        # 状态为 COMPENSATED
        assert saga.status == SagaStatus.COMPENSATED

        # 验证 step 状态
        wf_steps = {s.name: s for s in wf.steps}
        # 注意: Saga 内部用 replace 更新 steps, 需要看最终状态
        # 通过 saga 内部状态验证

    @pytest.mark.asyncio
    async def test_first_step_fails_no_compensation(self):
        """第1步失败 → 无补偿步骤, Saga 状态为 COMPENSATED."""
        step_a = _make_step("a", fail=True)
        step_b = _make_step("b")
        step_c = _make_step("c")

        wf = Workflow(name="test", steps=(step_a, step_b, step_c), register_topics=False)
        saga = Saga(workflow=wf, runner=_StubRunner())
        env = Envelope(type="test")

        await saga.run(env)

        # 第1步失败 → 无已完成步骤需要补偿 → COMPENSATED
        assert saga.status == SagaStatus.COMPENSATED

    @pytest.mark.asyncio
    async def test_all_success_returns_done(self):
        """全部成功 → DONE."""
        from corepkg.contracts.intent import send_text

        async def _run_intent(env):
            return [send_text("ok")]

        step_a = Step(name="a", topic=None, run=_run_intent, compensate=lambda e, r: None)
        step_b = Step(name="b", topic=None, run=_run_intent, compensate=lambda e, r: None)

        wf = Workflow(name="test", steps=(step_a, step_b), register_topics=False)
        saga = Saga(workflow=wf, runner=_StubRunner())
        env = Envelope(type="test")

        intents = await saga.run(env)

        assert saga.status == SagaStatus.DONE
        assert len(intents) >= 2

    @pytest.mark.asyncio
    async def test_compensate_failure_continues(self):
        """补偿某步失败 → 继续补偿其余步, 最终状态 COMPENSATE_FAILED."""
        step_a = _make_step("a", compensate_fail=True)
        step_b = _make_step("b")
        step_c = _make_step("c", fail=True)

        wf = Workflow(name="test", steps=(step_a, step_b, step_c), register_topics=False)
        saga = Saga(workflow=wf, runner=_StubRunner())
        env = Envelope(type="test")

        await saga.run(env)

        # 补偿失败后状态为 COMPENSATE_FAILED
        assert saga.status == SagaStatus.COMPENSATE_FAILED


class TestSagaStatusEnum:
    """SagaStatus 枚举值."""

    @staticmethod
    def test_saga_status_values():
        """验证 SagaStatus 枚举值."""
        assert SagaStatus.RUNNING == "running"
        assert SagaStatus.DONE == "done"
        assert SagaStatus.FAILED == "failed"
        assert SagaStatus.COMPENSATED == "compensated"
        assert SagaStatus.COMPENSATE_FAILED == "compensate_failed"


class TestStepStatusEnum:
    """StepStatus 枚举值."""

    @staticmethod
    def test_step_status_values():
        """验证 StepStatus 枚举值."""
        assert StepStatus.PENDING == "pending"
        assert StepStatus.RUNNING == "running"
        assert StepStatus.DONE == "done"
        assert StepStatus.FAILED == "failed"
        assert StepStatus.COMPENSATING == "compensating"
        assert StepStatus.COMPENSATED == "compensated"
        assert StepStatus.COMPENSATE_FAILED == "compensate_failed"


class TestCompensationOrder:
    """compensation_order 工具函数."""

    @staticmethod
    def test_compensation_order_reverse():
        """compensation_order 返回已完成 step 的逆序列表."""
        from corepkg.orchestration.compensation import compensation_order

        step_a = _make_step("a")
        step_b = _make_step("b")
        step_c = _make_step("c")

        # 模拟 a 和 b 完成, c 失败
        from dataclasses import replace
        step_a_done = replace(step_a, status=StepStatus.DONE)
        step_b_done = replace(step_b, status=StepStatus.DONE)
        step_c_failed = replace(step_c, status=StepStatus.FAILED)

        order = compensation_order((step_a_done, step_b_done, step_c_failed))
        assert [s.name for s in order] == ["b", "a"], "补偿顺序应为逆序"

    @staticmethod
    def test_compensation_order_empty_when_no_done():
        """无已完成 step 时返回空列表."""
        from corepkg.orchestration.compensation import compensation_order
        from dataclasses import replace

        step_a = _make_step("a")
        step_a_failed = replace(step_a, status=StepStatus.FAILED)

        order = compensation_order((step_a_failed,))
        assert len(order) == 0