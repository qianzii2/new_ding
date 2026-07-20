# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga / Workflow / Step 单元测试 (PR-14)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Never

import pytest

from adapters.workflows import MemorySagaStore
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.rule import RegexRule
from corepkg.contracts.semantic import TopicRegistry, topic_from_type
from corepkg.orchestration import Saga, SagaStatus, Step, StepStatus, Workflow, workflow
from corepkg.orchestration.compensation import compensation_order
from corepkg.runtime.handler import handler
from tests.unit.core.asserts import (
    expect_equal,
    expect_none,
    expect_not_in,
    expect_not_none,
    expect_true,
)


def _env() -> Envelope:
    return Envelope(type="order.query", source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"))


@dataclass
class _NoopRunner:
    """Saga.runner 桩,提供 saga_store 属性."""

    saga_store: Any = None


class _TestStepLifecycle:
    @staticmethod
    def test_step_init_status_pending() -> None:
        def _r(_env: Envelope) -> None:
            return None

        def _c(_env: Envelope, _result: Any) -> None:
            return None

        s = Step(name="a", topic=None, run=_r, compensate=_c)
        expect_equal(s.status, StepStatus.PENDING, "s.status == StepStatus.PENDING")
        expect_none(s.result, "s.result is None")
        expect_none(s.error, "s.error is None")


class _TestSagaSerialExecution:
    @staticmethod
    @pytest.mark.asyncio
    async def test_all_steps_done() -> None:
        log: list[str] = []

        def r1(_env: Envelope) -> str:
            log.append("r1")
            return "r1_res"

        def r2(_env: Envelope) -> None:
            log.append("r2")

        def comp(_env: Envelope, _result: Any) -> None:
            log.append(f"comp:{_result}")

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp)
        s2 = Step(name="s2", topic=None, run=r2, compensate=comp)
        wf = Workflow(name="all_done", steps=(s1, s2), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.DONE, "saga.status == SagaStatus.DONE")
        expect_equal(log, ["r1", "r2"], 'log == ["r1", "r2"]')

    @staticmethod
    @pytest.mark.asyncio
    async def test_step_fail_triggers_compensation_in_reverse() -> None:
        log: list[str] = []
        # Intentional failure message used by the assertion; stored in a variable
        # so ruff EM101/TRY003 stay quiet.
        r2_fail_msg = "r2 故意失败"

        def r1(_env: Envelope) -> str:
            log.append("r1")
            return "r1_done"

        def r2(_env: Envelope) -> Never:
            log.append("r2")
            raise RuntimeError(r2_fail_msg)

        def r3(_env: Envelope) -> None:
            log.append("r3")  # not expected to execute

        def comp(_env: Envelope, _result: Any) -> None:
            log.append(f"comp:{_result}")

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp)
        s2 = Step(name="s2", topic=None, run=r2, compensate=comp)
        s3 = Step(name="s3", topic=None, run=r3, compensate=comp)
        wf = Workflow(name="reverse", steps=(s1, s2, s3), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        expect_equal(log, ["r1", "r2", "comp:r1_done"], 'log == ["r1", "r2", "comp:r1_done"]')
        expect_equal(saga.status, SagaStatus.COMPENSATED, "saga.status == SagaStatus.COMPENSATED")

    @staticmethod
    @pytest.mark.asyncio
    async def test_first_step_fail_no_compensation() -> None:
        first_fail_msg = "first fail"
        assertion_fail_msg = "should not compensate"

        def r1(_env: Envelope) -> Never:
            raise RuntimeError(first_fail_msg)

        def comp(_env: Envelope, _result: Any) -> Never:
            raise AssertionError(assertion_fail_msg)

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp)
        wf = Workflow(name="first_fail", steps=(s1,), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.COMPENSATED, "首步失败后应完成补偿")


class _TestWorkflowDecorator:
    @staticmethod
    def setup_method() -> None:
        TopicRegistry.reset()

    @staticmethod
    def teardown_method() -> None:
        TopicRegistry.reset()

    @staticmethod
    def test_workflow_decorator_collects_steps() -> None:
        def r(_env: Envelope) -> None:
            return None

        def c(_env: Envelope, _result: Any) -> None:
            return None

        topic = topic_from_type("order.query")

        @workflow(name="swap_test")
        class W:
            step_a = Step(name="a", topic=topic, run=r, compensate=c)
            step_b = Step(name="b", topic=None, run=r, compensate=c)

        wf = W.__workflow__
        expect_true(isinstance(wf, Workflow), "isinstance(wf, Workflow)")
        expect_equal(wf.name, "swap_test", 'wf.name == "swap_test"')
        expect_equal(
            [s.name for s in wf.steps], ["a", "b"], '[s.name for s in wf.steps] == ["a", "b"]'
        )

    @staticmethod
    def test_workflow_registers_topic_to_global_registry() -> None:
        def r(_env: Envelope) -> None:
            return None

        def c(_env: Envelope, _result: Any) -> None:
            return None

        topic = topic_from_type("urgent")

        @workflow(name="reg_wf")
        class W:
            step_a = Step(name="a", topic=topic, run=r, compensate=c)

        subs = TopicRegistry.instance().subscribers(topic)
        expect_equal(subs, [W.__workflow__], "subs == [W.__workflow__]")

    @staticmethod
    def test_workflow_register_topics_false() -> None:
        def r(_env: Envelope) -> None:
            return None

        def c(_env: Envelope, _result: Any) -> None:
            return None

        topic = topic_from_type("oncall.today")

        @workflow(name="no_reg", register_topics=False)
        class W:
            step_a = Step(name="a", topic=topic, run=r, compensate=c)

        subs = TopicRegistry.instance().subscribers(topic)
        expect_not_in(W.__workflow__, subs, "禁用主题注册时工作流不应成为订阅者")


class _TestCompensationOrder:
    @staticmethod
    def test_picks_done_steps_reversed() -> None:
        def r(_env: Envelope) -> None:
            return None

        def c(_env: Envelope, _result: Any) -> None:
            return None

        s1 = Step(name="a", topic=None, run=r, compensate=c, status=StepStatus.DONE)
        s2 = Step(name="b", topic=None, run=r, compensate=c, status=StepStatus.DONE)
        s3 = Step(name="c", topic=None, run=r, compensate=c, status=StepStatus.FAILED)
        order = compensation_order((s1, s2, s3))
        expect_equal([s.name for s in order], ["b", "a"], '[s.name for s in order] == ["b", "a"]')


class _TestSagaWithMemoryStore:
    @staticmethod
    @pytest.mark.asyncio
    async def test_saga_persists_step_status() -> None:
        def r1(_env: Envelope) -> str:
            return "x"

        def r2(_env: Envelope) -> None:
            return None

        def c(_env: Envelope, _result: Any) -> None:
            return None

        store = MemorySagaStore()
        wf = Workflow(
            name="with_store",
            steps=(
                Step(name="a", topic=None, run=r1, compensate=c),
                Step(name="b", topic=None, run=r2, compensate=c),
            ),
            register_topics=False,
        )
        saga = Saga(workflow=wf, runner=_NoopRunner(saga_store=store))
        await saga.run(_env())
        item = await store.get(saga.saga_id)
        expect_not_none(item, "Saga 状态应写入存储")
        expect_equal(item["workflow_name"], "with_store", 'item["workflow_name"] == "with_store"')
        expect_equal(
            [s["name"] for s in item["steps"]],
            ["a", "b"],
            '[s["name"] for s in item["steps"]] == ["a", "b"]',
        )
        expect_true(
            all(s["status"] == "done" for s in item["steps"]),
            'all(s["status"] == "done" for s in item["steps"])',
        )


class _TestHandlerWithWorkflowFlag:
    @staticmethod
    def test_handler_decorator_rejects_invalid_workflow_config() -> None:
        with pytest.raises(ValueError, match="block=True"):
            handler(
                rules=[RegexRule(r".*")],
                block=False,
                is_workflow=True,
                workflow_name="x",
            )

        with pytest.raises(ValueError, match="workflow_name"):
            handler(
                rules=[RegexRule(r".*")],
                is_workflow=True,
            )

    @staticmethod
    def test_handler_accepts_workflow_config() -> None:
        @handler(
            rules=[RegexRule(r".*")],
            is_workflow=True,
            workflow_name="swap_test",
        )
        def h(_env: Envelope, _send: Any) -> None:
            return None

        spec = h.__handler_spec__
        expect_true(spec.is_workflow, "handler 应标记为工作流")
        expect_equal(spec.workflow_name, "swap_test", 'spec.workflow_name == "swap_test"')
        expect_true(spec.block, "工作流 handler 应阻断后续匹配")


TestCompensationOrder = _TestCompensationOrder
TestHandlerWithWorkflowFlag = _TestHandlerWithWorkflowFlag
TestSagaSerialExecution = _TestSagaSerialExecution
TestSagaWithMemoryStore = _TestSagaWithMemoryStore
TestStepLifecycle = _TestStepLifecycle
TestWorkflowDecorator = _TestWorkflowDecorator
