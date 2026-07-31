# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga 编排器单元测试."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.semantic import SemanticTopic
from corepkg.orchestration.saga import Saga, SagaStatus
from corepkg.orchestration.step import Step
from tests.unit.corepkg.asserts import expect_equal, expect_true

# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _env(
    text: str = "test",
    type_: str = "test.event",
) -> Envelope:
    return Envelope(
        type=type_,
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name="test_bot"),
    )


def _fake_topic() -> SemanticTopic | None:
    return SemanticTopic(kind="intent", version=1, action="test.action")


class _FakeWorkflow:
    """测试用的 FakeWorkflow."""

    def __init__(self, steps: tuple[Step, ...] | None = None, name: str = "test_workflow") -> None:
        self.steps = steps or ()
        self.name = name


class _FakeSagaStore:
    """测试用的 SagaStore."""

    def __init__(self) -> None:
        self._data: dict[str, list[dict[str, Any]]] = {}

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        self._data[saga_id] = steps

    def get(self, saga_id: str) -> list[dict[str, Any]] | None:
        return self._data.get(saga_id)


# ---------------------------------------------------------------------------
# Saga 基础测试
# ---------------------------------------------------------------------------


class _TestSagaBasics:
    @staticmethod
    def test_default_status() -> None:
        workflow = _FakeWorkflow()
        saga = Saga(workflow=workflow, runner=None)
        expect_equal(saga.status, SagaStatus.RUNNING)

    @staticmethod
    def test_custom_saga_id() -> None:
        workflow = _FakeWorkflow()
        saga = Saga(workflow=workflow, runner=None, saga_id="custom_id")
        expect_equal(saga.saga_id, "custom_id")

    @staticmethod
    def test_auto_generated_saga_id() -> None:
        workflow = _FakeWorkflow()
        saga = Saga(workflow=workflow, runner=None)
        expect_true(saga.saga_id is not None and len(saga.saga_id) > 0, "saga_id 非空")


# ---------------------------------------------------------------------------
# Saga.run() 成功流程测试
# ---------------------------------------------------------------------------


class _TestSagaRunSuccess:
    @staticmethod
    @pytest.mark.asyncio
    async def test_empty_workflow_completes() -> None:
        workflow = _FakeWorkflow(steps=())
        saga = Saga(workflow=workflow, runner=None)

        result = await saga.run(_env())
        expect_equal(result, [])
        expect_equal(saga.status, SagaStatus.DONE)

    @staticmethod
    @pytest.mark.asyncio
    async def test_single_step_success() -> None:
        step = Step(
            name="step1",
            topic=_fake_topic(),
            run=lambda env: None,
            compensate=lambda env, result: None,
        )
        workflow = _FakeWorkflow(steps=(step,))
        saga = Saga(workflow=workflow, runner=None)

        result = await saga.run(_env())
        expect_equal(result, [])
        expect_equal(saga.status, SagaStatus.DONE)

    @staticmethod
    @pytest.mark.asyncio
    async def test_multiple_steps_sequential() -> None:
        execution_order: list[str] = []

        async def run1(env: Envelope) -> None:
            await asyncio.sleep(0)
            execution_order.append("run1")

        async def run2(env: Envelope) -> None:
            await asyncio.sleep(0)
            execution_order.append("run2")

        async def run3(env: Envelope) -> None:
            await asyncio.sleep(0)
            execution_order.append("run3")

        steps = (
            Step(name="step1", topic=_fake_topic(), run=run1, compensate=lambda env, r: None),
            Step(name="step2", topic=_fake_topic(), run=run2, compensate=lambda env, r: None),
            Step(name="step3", topic=_fake_topic(), run=run3, compensate=lambda env, r: None),
        )
        workflow = _FakeWorkflow(steps=steps)
        saga = Saga(workflow=workflow, runner=None)

        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.DONE)
        expect_equal(execution_order, ["run1", "run2", "run3"])

    @staticmethod
    @pytest.mark.asyncio
    async def test_step_returns_intent() -> None:
        intent = send_text("hello", target=None)

        async def run(env: Envelope) -> Intent:
            await asyncio.sleep(0)
            return intent

        step = Step(name="step1", topic=_fake_topic(), run=run, compensate=lambda env, r: None)
        workflow = _FakeWorkflow(steps=(step,))
        saga = Saga(workflow=workflow, runner=None)

        result = await saga.run(_env())
        expect_equal(len(result), 1)
        expect_equal(result[0], intent)
        expect_equal(saga.status, SagaStatus.DONE)

    @staticmethod
    @pytest.mark.asyncio
    async def test_step_returns_intent_list() -> None:
        intents = [send_text("a", target=None), send_text("b", target=None)]

        async def run(env: Envelope) -> list[Intent]:
            await asyncio.sleep(0)
            return intents

        step = Step(name="step1", topic=_fake_topic(), run=run, compensate=lambda env, r: None)
        workflow = _FakeWorkflow(steps=(step,))
        saga = Saga(workflow=workflow, runner=None)

        result = await saga.run(_env())
        expect_equal(len(result), 2)
        expect_equal(result, intents)


# ---------------------------------------------------------------------------
# Saga.run() 失败与补偿测试
# ---------------------------------------------------------------------------


class _TestSagaRunFailure:
    @staticmethod
    @pytest.mark.asyncio
    async def test_step_failure_triggers_compensation() -> None:
        compensation_order: list[str] = []

        async def run1(env: Envelope) -> None:
            await asyncio.sleep(0)
            return

        async def run2(env: Envelope) -> None:
            await asyncio.sleep(0)
            raise RuntimeError("Step 2 failed")

        async def run3(env: Envelope) -> None:
            await asyncio.sleep(0)
            return

        async def compensate1(env: Envelope, result: Any) -> None:
            await asyncio.sleep(0)
            compensation_order.append("compensate1")

        async def compensate2(env: Envelope, result: Any) -> None:
            await asyncio.sleep(0)
            compensation_order.append("compensate2")

        async def compensate3(env: Envelope, result: Any) -> None:
            await asyncio.sleep(0)
            compensation_order.append("compensate3")

        steps = (
            Step(name="step1", topic=_fake_topic(), run=run1, compensate=compensate1),
            Step(name="step2", topic=_fake_topic(), run=run2, compensate=compensate2),
            Step(name="step3", topic=_fake_topic(), run=run3, compensate=compensate3),
        )
        workflow = _FakeWorkflow(steps=steps)
        saga = Saga(workflow=workflow, runner=None)

        result = await saga.run(_env())
        expect_equal(saga.status, SagaStatus.COMPENSATED)
        expect_equal(result, [])
        # 逆序补偿：只补偿 step1(step2 失败后未完成，step3 未执行)
        expect_equal(len(compensation_order), 1)
        expect_equal(compensation_order[0], "compensate1")

    @staticmethod
    @pytest.mark.asyncio
    async def test_first_step_failure_no_compensation() -> None:
        compensation_called: bool = False

        async def run1(env: Envelope) -> None:
            await asyncio.sleep(0)
            raise RuntimeError("Step 1 failed")

        async def compensate1(env: Envelope, result: Any) -> None:
            await asyncio.sleep(0)
            nonlocal compensation_called
            compensation_called = True

        step = Step(name="step1", topic=_fake_topic(), run=run1, compensate=compensate1)
        workflow = _FakeWorkflow(steps=(step,))
        saga = Saga(workflow=workflow, runner=None)

        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.COMPENSATED)
        expect_true(not compensation_called, "第一步失败不应触发补偿")

    @staticmethod
    @pytest.mark.asyncio
    async def test_step_failure_marked_in_status() -> None:
        async def run1(env: Envelope) -> None:
            await asyncio.sleep(0)
            return

        async def run2(env: Envelope) -> None:
            await asyncio.sleep(0)
            raise ValueError("Step 2 failed")

        steps = (
            Step(name="step1", topic=_fake_topic(), run=run1, compensate=lambda env, r: None),
            Step(name="step2", topic=_fake_topic(), run=run2, compensate=lambda env, r: None),
        )
        workflow = _FakeWorkflow(steps=steps)
        saga = Saga(workflow=workflow, runner=None)

        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.COMPENSATED)


# ---------------------------------------------------------------------------
# Saga 持久化测试
# ---------------------------------------------------------------------------


class _TestSagaPersistence:
    @staticmethod
    @pytest.mark.asyncio
    async def test_persistence_called() -> None:
        store = _FakeSagaStore()

        class RunnerWithStore:
            saga_store = store

        async def run1(env: Envelope) -> None:
            await asyncio.sleep(0)
            return

        step = Step(name="step1", topic=_fake_topic(), run=run1, compensate=lambda env, r: None)
        workflow = _FakeWorkflow(steps=(step,))
        saga = Saga(workflow=workflow, runner=RunnerWithStore())

        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.DONE)
        # 验证持久化被调用
        persisted = store.get(saga.saga_id)
        expect_true(persisted is not None, "Saga 应该被持久化")

    @staticmethod
    @pytest.mark.asyncio
    async def test_persistence_failure_ignored() -> None:
        class FailingStore:
            async def put(self, *args: Any, **kwargs: Any) -> None:
                raise RuntimeError("Persistence failed")

        class RunnerWithFailingStore:
            saga_store = FailingStore()

        async def run1(env: Envelope) -> None:
            await asyncio.sleep(0)
            return

        step = Step(name="step1", topic=_fake_topic(), run=run1, compensate=lambda env, r: None)
        workflow = _FakeWorkflow(steps=(step,))
        saga = Saga(workflow=workflow, runner=RunnerWithFailingStore())

        # 不应抛出异常
        result = await saga.run(_env())
        expect_equal(result, [])


# ---------------------------------------------------------------------------
# SagaStatus 测试
# ---------------------------------------------------------------------------


class _TestSagaStatus:
    @staticmethod
    def test_status_values() -> None:
        expect_equal(SagaStatus.RUNNING.value, "running")
        expect_equal(SagaStatus.DONE.value, "done")
        expect_equal(SagaStatus.FAILED.value, "failed")
        expect_equal(SagaStatus.COMPENSATED.value, "compensated")
        expect_equal(SagaStatus.COMPENSATE_FAILED.value, "compensate_failed")


# ---------------------------------------------------------------------------
# 端到端测试
# ---------------------------------------------------------------------------


class _TestSagaEndToEnd:
    @staticmethod
    @pytest.mark.asyncio
    async def test_order_processing_workflow() -> None:
        """模拟订单处理 Saga."""
        created_order: bool = False
        reserved_inventory: bool = False
        charged_payment: bool = False
        order_id: str = ""

        async def create_order(env: Envelope) -> str:
            await asyncio.sleep(0)
            nonlocal order_id, created_order
            order_id = "order-123"
            created_order = True
            return order_id

        async def reserve_inventory(env: Envelope) -> None:
            await asyncio.sleep(0)
            nonlocal reserved_inventory
            reserved_inventory = True

        async def charge_payment(env: Envelope) -> None:
            await asyncio.sleep(0)
            nonlocal charged_payment
            charged_payment = True

        async def compensate_payment(env: Envelope, result: Any) -> None:
            await asyncio.sleep(0)
            nonlocal charged_payment
            charged_payment = False

        async def compensate_inventory(env: Envelope, result: Any) -> None:
            await asyncio.sleep(0)
            nonlocal reserved_inventory
            reserved_inventory = False

        steps = (
            Step(
                name="create_order",
                topic=_fake_topic(),
                run=create_order,
                compensate=lambda env, r: None,
            ),
            Step(
                name="reserve_inventory",
                topic=_fake_topic(),
                run=reserve_inventory,
                compensate=compensate_inventory,
            ),
            Step(
                name="charge_payment",
                topic=_fake_topic(),
                run=charge_payment,
                compensate=compensate_payment,
            ),
        )
        workflow = _FakeWorkflow(steps=steps)
        saga = Saga(workflow=workflow, runner=None)

        await saga.run(_env())

        expect_equal(saga.status, SagaStatus.DONE)
        expect_true(created_order, "订单应该被创建")
        expect_true(reserved_inventory, "库存应该被预留")
        expect_true(charged_payment, "支付应该被扣款")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestSagaBasics = _TestSagaBasics
TestSagaRunSuccess = _TestSagaRunSuccess
TestSagaRunFailure = _TestSagaRunFailure
TestSagaPersistence = _TestSagaPersistence
TestSagaStatus = _TestSagaStatus
TestSagaEndToEnd = _TestSagaEndToEnd
