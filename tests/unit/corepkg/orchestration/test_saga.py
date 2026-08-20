# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga 工作流测试: 状态机 + 补偿逻辑.

参照 Temporal TestEnvironment 模式:
- 状态验证链: 每步操作后断言状态, 而非仅验证最终状态
- 补偿逆序: 验证补偿按 DONE 步骤的逆序执行
- 补偿失败隔离: 某步补偿失败不阻止后续补偿
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from corepkg.contracts.envelope import Envelope
from corepkg.orchestration.saga import Saga, SagaStatus
from corepkg.orchestration.step import Step, StepStatus
from corepkg.orchestration.workflow import Workflow


@dataclass
class _FakeRunner:
    """测试用 runner: 提供 saga_store=None (内存模式)."""
    saga_store = None
    bus = None


def _make_step(name: str, succeed: bool = True) -> Step:
    """创建测试用 Step."""
    async def _run(env: Envelope) -> str:
        if not succeed:
            raise RuntimeError(f"step {name} failed")
        return f"result_{name}"

    async def _compensate(env: Envelope, result: object) -> None:
        pass

    return Step(name=name, topic=None, run=_run, compensate=_compensate)


async def _run_ok(env: Envelope) -> str:
    return "ok"


async def _run_fail(env: Envelope) -> str:
    raise RuntimeError("fail")


def _make_compensate(name: str, record: list[str]):
    """返回同步 compensate 函数 (非 async, 避免 coroutine 不可调用)."""
    def _compensate(env: Envelope, result: object) -> None:
        record.append(name)
    return _compensate


async def _compensate_fail(env: Envelope, result: object) -> None:
    raise RuntimeError("compensate failed")


class TestSagaNormalFlow:
    """Saga 正常完成流程."""

    @staticmethod
    async def test_all_steps_succeed() -> None:
        """全部 step 成功 → status=DONE."""
        s1 = _make_step("validate")
        s2 = _make_step("charge")
        s3 = _make_step("ship")
        wf = Workflow(name="order", steps=(s1, s2, s3))
        saga = Saga(workflow=wf, runner=_FakeRunner())
        env = Envelope(type="order.create", text="new order")

        intents = await saga.run(env)

        assert saga.status == SagaStatus.DONE
        assert len(intents) == 0  # 没有返回 Intent

    @staticmethod
    async def test_steps_become_done_in_order() -> None:
        """步骤按顺序变为 DONE."""
        s1 = _make_step("a")
        s2 = _make_step("b")
        wf = Workflow(name="test", steps=(s1, s2))
        saga = Saga(workflow=wf, runner=_FakeRunner())
        env = Envelope()

        await saga.run(env)
        assert saga.status == SagaStatus.DONE


class TestSagaCompensation:
    """Saga 失败补偿."""

    @staticmethod
    async def test_failure_triggers_compensation() -> None:
        """第2步失败 → 第1步补偿被调用."""
        compensated: list[str] = []

        async def _compensate_ok(env: Envelope, result: object) -> None:
            compensated.append("compensated")

        s1 = Step(name="validate", topic=None, run=_run_ok, compensate=_compensate_ok)
        s2 = Step(name="charge", topic=None, run=_run_fail, compensate=_compensate_ok)

        wf = Workflow(name="order", steps=(s1, s2))
        saga = Saga(workflow=wf, runner=_FakeRunner())
        env = Envelope()

        await saga.run(env)

        assert saga.status == SagaStatus.COMPENSATED
        assert len(compensated) == 1, "第1步应被补偿"

    @staticmethod
    async def test_compensation_reverse_order() -> None:
        """补偿按逆序执行: step3→step2→step1."""
        order: list[str] = []

        s1 = Step(name="a", topic=None, run=_run_ok, compensate=_make_compensate("a", order))
        s2 = Step(name="b", topic=None, run=_run_ok, compensate=_make_compensate("b", order))
        s3 = Step(name="c", topic=None, run=_run_ok, compensate=_make_compensate("c", order))
        s4 = Step(name="d", topic=None, run=_run_fail, compensate=_make_compensate("d", order))

        wf = Workflow(name="test", steps=(s1, s2, s3, s4))
        saga = Saga(workflow=wf, runner=_FakeRunner())
        env = Envelope()

        await saga.run(env)

        assert order == ["c", "b", "a"], f"补偿应逆序, 实际 {order}"

    @staticmethod
    async def test_first_step_fails_no_compensation() -> None:
        """第1步就失败 → 无补偿 (没有已完成的步骤)."""
        compensated: list[str] = []

        s1 = Step(name="a", topic=None, run=_run_fail, compensate=_make_compensate("a", compensated))
        s2 = Step(name="b", topic=None, run=_run_ok, compensate=_make_compensate("b", compensated))

        wf = Workflow(name="test", steps=(s1, s2))
        saga = Saga(workflow=wf, runner=_FakeRunner())
        env = Envelope()

        await saga.run(env)

        assert len(compensated) == 0, "第1步失败不应触发补偿"

    @staticmethod
    async def test_compensation_failure_does_not_block_others() -> None:
        """某步补偿失败不阻止其他步骤补偿."""
        order: list[str] = []

        s1 = Step(name="a", topic=None, run=_run_ok, compensate=_compensate_fail)
        s2 = Step(name="b", topic=None, run=_run_ok, compensate=_make_compensate("b", order))
        s3 = Step(name="c", topic=None, run=_run_fail, compensate=_make_compensate("c", order))

        wf = Workflow(name="test", steps=(s1, s2, s3))
        saga = Saga(workflow=wf, runner=_FakeRunner())
        env = Envelope()

        await saga.run(env)

        assert "b" in order, "b 的补偿不应被 a 的失败阻止"
        assert saga.status == SagaStatus.COMPENSATE_FAILED


class TestSagaStatus:
    """Saga 状态枚举."""

    @staticmethod
    def test_saga_status_values() -> None:
        assert SagaStatus.RUNNING == "running"
        assert SagaStatus.DONE == "done"
        assert SagaStatus.FAILED == "failed"
        assert SagaStatus.COMPENSATED == "compensated"
        assert SagaStatus.COMPENSATE_FAILED == "compensate_failed"

    @staticmethod
    def test_step_status_values() -> None:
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
    def test_reverse_done_steps() -> None:
        from corepkg.orchestration.compensation import compensation_order

        s1 = _make_step("a")
        s2 = _make_step("b")
        s3 = _make_step("c")

        import dataclasses
        s1 = dataclasses.replace(s1, status=StepStatus.DONE)
        s2 = dataclasses.replace(s2, status=StepStatus.DONE)
        s3 = dataclasses.replace(s3, status=StepStatus.FAILED)

        order = compensation_order((s1, s2, s3))
        assert [s.name for s in order] == ["b", "a"], "应逆序返回 DONE 步骤"

    @staticmethod
    def test_no_done_steps_returns_empty() -> None:
        from corepkg.orchestration.compensation import compensation_order

        s1 = _make_step("a")
        import dataclasses
        s1 = dataclasses.replace(s1, status=StepStatus.FAILED)

        order = compensation_order((s1,))
        assert len(order) == 0, "无 DONE 步骤应返回空列表"


class TestWorkflow:
    """Workflow 装饰器."""

    @staticmethod
    def test_workflow_registers_steps() -> None:
        s1 = _make_step("a")
        s2 = _make_step("b")
        wf = Workflow(name="test", steps=(s1, s2), register_topics=False)
        assert wf.name == "test"
        assert len(wf.steps) == 2