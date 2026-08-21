# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga 全状态机测试: DONE / FAILED / COMPENSATED / COMPENSATE_FAILED (P1-03).

参照 Temporal Saga 模式，验证 Saga 编排器的全部 5 个状态转移。
"""
from __future__ import annotations

import pytest
from corepkg.contracts.envelope import Envelope
from corepkg.orchestration.saga import Saga, SagaCompleted, SagaStatus
from corepkg.orchestration.step import Step, StepStatus
from corepkg.orchestration.workflow import Workflow


# ---------------------------------------------------------------------------
# 测试辅助: Step 工厂
# ---------------------------------------------------------------------------

async def _run_ok(env: Envelope) -> str:
    return "ok"


async def _run_fail(env: Envelope) -> None:
    msg = "step failed"
    raise RuntimeError(msg)


async def _compensate_ok(env: Envelope, result: object) -> None:
    pass


async def _compensate_fail(env: Envelope, result: object) -> None:
    msg = "compensate failed"
    raise RuntimeError(msg)


def _make_step(name: str, *, fail: bool = False, compensate_fail: bool = False) -> Step:
    return Step(
        name=name,
        topic=None,
        run=_run_fail if fail else _run_ok,
        compensate=_compensate_fail if compensate_fail else _compensate_ok,
    )


class _StubRunner:
    """Saga 测试桩，提供 saga_store 与 bus."""
    def __init__(self):
        self.saga_store: dict[str, list[dict]] = {}
        self.bus = _StubBus()

    async def put(self, saga_id: str, workflow_name: str, steps: list[dict]) -> None:
        self.saga_store[saga_id] = steps


class _StubBus:
    def __init__(self):
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)


# ---------------------------------------------------------------------------
# 全状态机测试
# ---------------------------------------------------------------------------

class TestSagaFullStateMachine:
    """Saga 全部 5 个状态转移."""

    @pytest.mark.asyncio
    async def test_saga_done_all_steps_succeed(self):
        """S015: 所有 step 成功 → DONE."""
        workflow = Workflow(
            name="test_done",
            steps=(
                _make_step("s1"),
                _make_step("s2"),
                _make_step("s3"),
            ),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-001", type="test")

        _intents = await saga.run(env)

        assert saga.status == SagaStatus.DONE
        assert len(runner.bus.events) == 1
        assert isinstance(runner.bus.events[0], SagaCompleted)
        assert runner.bus.events[0].status == SagaStatus.DONE

    @pytest.mark.asyncio
    async def test_saga_failed_step_throws(self):
        """S016: 任一步骤失败 → FAILED, 触发补偿."""
        workflow = Workflow(
            name="test_failed",
            steps=(
                _make_step("s1"),
                _make_step("s2", fail=True),
                _make_step("s3"),
            ),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-002", type="test")

        _intents = await saga.run(env)

        assert saga.status in {SagaStatus.COMPENSATED, SagaStatus.COMPENSATE_FAILED}
        assert len(runner.bus.events) == 1
        assert runner.bus.events[0].status in {
            SagaStatus.COMPENSATED,
            SagaStatus.COMPENSATE_FAILED,
        }

    @pytest.mark.asyncio
    async def test_saga_compensated_all_compensate_succeed(self):
        """S018: 失败后补偿全部成功 → COMPENSATED."""
        workflow = Workflow(
            name="test_compensated",
            steps=(
                _make_step("s1"),
                _make_step("s2", fail=True),
            ),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-003", type="test")

        _intents = await saga.run(env)

        assert saga.status == SagaStatus.COMPENSATED
        assert len(runner.bus.events) == 1
        assert runner.bus.events[0].status == SagaStatus.COMPENSATED

    @pytest.mark.asyncio
    async def test_saga_compensate_failed_compensate_throws(self):
        """S019: 补偿失败 → COMPENSATE_FAILED.
        s1 成功, s2 成功, s3 失败.
        补偿逆序: s2.compensate 失败 → COMPENSATE_FAILED."""
        workflow = Workflow(
            name="test_compensate_failed",
            steps=(
                _make_step("s1"),
                _make_step("s2", compensate_fail=True),  # compensate 会失败
                _make_step("s3", fail=True),  # run 会失败
            ),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-004", type="test")

        _intents = await saga.run(env)

        assert saga.status == SagaStatus.COMPENSATE_FAILED
        assert len(runner.bus.events) == 1
        assert runner.bus.events[0].status == SagaStatus.COMPENSATE_FAILED

    @pytest.mark.asyncio
    async def test_saga_single_step_done(self):
        """单步 Saga 成功 → DONE."""
        workflow = Workflow(
            name="test_single",
            steps=(_make_step("only"),),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-005", type="test")

        _intents = await saga.run(env)

        assert saga.status == SagaStatus.DONE


class TestSagaCompensationOrder:
    """补偿顺序: 逆序补偿已完成 step."""

    @pytest.mark.asyncio
    async def test_compensation_reverse_order(self):
        """补偿顺序为逆序 (s3 → s2 → s1)."""
        compensate_order: list[str] = []

        async def _run(name: str):
            async def _fn(env: Envelope) -> str:
                return name
            return _fn

        async def _compensate(name: str):
            async def _fn(env: Envelope, result: object) -> None:
                compensate_order.append(name)
            return _fn

        workflow = Workflow(
            name="test_order",
            steps=(
                Step(name="s1", topic=None, run=await _run("s1"), compensate=await _compensate("s1")),
                Step(name="s2", topic=None, run=await _run("s2"), compensate=await _compensate("s2")),
                Step(name="s3", topic=None, run=_run_fail, compensate=await _compensate("s3")),
            ),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-006", type="test")

        await saga.run(env)

        # s3 失败，逆序补偿 s2 → s1（s3 本身未完成，不进补偿链）
        assert compensate_order == ["s2", "s1"], (
            f"补偿顺序应为 ['s2', 's1'], 实际 {compensate_order}"
        )


class TestSagaEventPublishing:
    """SagaCompleted 事件发布."""

    @pytest.mark.asyncio
    async def test_saga_done_publishes_event(self):
        """DONE 状态发布 SagaCompleted."""
        workflow = Workflow(
            name="test_event",
            steps=(_make_step("s1"),),
        )
        runner = _StubRunner()
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-007", type="test", trace_id="trace-007")

        await saga.run(env)

        assert len(runner.bus.events) == 1
        event = runner.bus.events[0]
        assert isinstance(event, SagaCompleted)
        assert event.workflow_name == "test_event"
        assert event.status == SagaStatus.DONE
        assert event.trace_id == "trace-007"

    @pytest.mark.asyncio
    async def test_saga_no_bus_no_crash(self):
        """无 bus 时不崩溃，静默跳过事件发布."""
        workflow = Workflow(
            name="test_no_bus",
            steps=(_make_step("s1"),),
        )
        runner = _StubRunner()
        runner.bus = None  # 无 bus
        saga = Saga(workflow=workflow, runner=runner)
        env = Envelope(id="env-008", type="test")

        _intents = await saga.run(env)

        assert saga.status == SagaStatus.DONE  # 不崩溃