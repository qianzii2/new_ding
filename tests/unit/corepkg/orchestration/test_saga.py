# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Saga / Workflow / Step 单元测试 ."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Never

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import RegexRule
from corepkg.contracts.semantic import TopicRegistry, topic_from_type
from corepkg.orchestration import Saga, SagaStatus, Step, StepStatus, Workflow, workflow
from corepkg.orchestration.compensation import compensation_order
from corepkg.runtime.handler import handler
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_in,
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


class _MemorySagaStore:
    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        self._items[saga_id] = {
            "saga_id": saga_id,
            "workflow_name": workflow_name,
            "steps": steps,
        }

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        return self._items.get(saga_id)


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

        store = _MemorySagaStore()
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


class _TestSagaCompensationFailure:
    """补偿中途失败:继续补偿剩余 step,最终状态为 COMPENSATE_FAILED."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_compensate_midway_failure_continues_others() -> None:
        log: list[str] = []
        first_fail_msg = "first comp 故意失败"

        def r1(_env: Envelope) -> str:
            log.append("r1")
            return "r1_res"

        def r2(_env: Envelope) -> str:
            log.append("r2")
            return "r2_res"

        def r3_fail(_env: Envelope) -> Never:
            log.append("r3")
            raise RuntimeError("r3 故意失败")

        def comp1(_env: Envelope, _result: Any) -> None:
            log.append("comp1")

        def comp2_fail(_env: Envelope, _result: Any) -> None:
            log.append("comp2")
            raise RuntimeError(first_fail_msg)

        def comp3(_env: Envelope, _result: Any) -> None:
            log.append("comp3")

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp1)
        s2 = Step(name="s2", topic=None, run=r2, compensate=comp2_fail)
        s3 = Step(name="s3", topic=None, run=r3_fail, compensate=comp3)
        wf = Workflow(name="comp_fail", steps=(s1, s2, s3), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        # 逆序补偿:s3 不需要补偿(它自己失败),从 s2 开始 → s2 失败 → s1 成功。
        expect_in("comp1", log, "s1 应被补偿")
        expect_in("comp2", log, "s2 应被尝试补偿")
        expect_equal(
            saga.status, SagaStatus.COMPENSATE_FAILED, "部分补偿失败后应为 COMPENSATE_FAILED"
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_compensate_exception_is_isolated() -> None:
        """comp 抛受支持异常后,后续 step 仍应被补偿。."""

        def r1(_env: Envelope) -> str:
            return "r1"

        def r2(_env: Envelope) -> Never:
            msg = "r2 boom"
            raise RuntimeError(msg)

        def comp1_fail(_env: Envelope, _result: Any) -> None:
            msg = "comp1 boom"
            raise RuntimeError(msg)

        def comp2(_env: Envelope, _result: Any) -> None:
            pass

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp1_fail)
        s2 = Step(name="s2", topic=None, run=r2, compensate=comp2)
        wf = Workflow(name="isolated", steps=(s1, s2), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.COMPENSATE_FAILED, "comp1 抛异常也应被隔离")


class _TestSagaSyncAsyncMixed:
    """step.run / compensate 同步 / 异步混用."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_sync_run_and_async_compensate() -> None:
        log: list[str] = []
        comp_msg = "async comp"

        def sync_run(_env: Envelope) -> str:
            log.append("sync_run")
            return "x"

        async def async_comp(_env: Envelope, _result: Any) -> None:
            del _env, _result
            log.append(comp_msg)

        s = Step(name="mix", topic=None, run=sync_run, compensate=async_comp)
        wf = Workflow(name="mix", steps=(s,), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.DONE, "sync run + async comp 应成功")
        expect_equal(log, ["sync_run"], "成功路径不应触发 comp")

    @staticmethod
    @pytest.mark.asyncio
    async def test_async_run_and_sync_compensate() -> None:
        log: list[str] = []

        # 同步先成功,触发后续 step 失败时的补偿路径。
        def sync_run(_env: Envelope) -> str:
            log.append("sync_run")
            return "x"

        async def async_run(_env: Envelope) -> Never:
            log.append("async_run")
            msg = "boom"
            raise RuntimeError(msg)

        def sync_comp(_env: Envelope, _result: Any) -> None:
            log.append("sync_comp")

        s1 = Step(name="mix_a", topic=None, run=sync_run, compensate=sync_comp)
        s2 = Step(name="mix_b", topic=None, run=async_run, compensate=sync_comp)
        wf = Workflow(name="mix2", steps=(s1, s2), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        expect_equal(
            saga.status, SagaStatus.COMPENSATED, "第一步 DONE + 第二步失败应触发第一步补偿"
        )
        expect_equal(
            log, ["sync_run", "async_run", "sync_comp"], "log 应记录 s1 run + s2 run + s1 comp"
        )


class _TestSagaReturnsIntents:
    """Saga.run 可以从 step.run 收集 Intent 列表(成功路径)."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_intent_from_step_run_returned() -> None:
        def r1(_env: Envelope) -> Intent:
            return send_text("ok")

        def c(_env: Envelope, _result: Any) -> None:
            pass

        s = Step(name="s", topic=None, run=r1, compensate=c)
        wf = Workflow(name="int", steps=(s,), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        intents = await saga.run(_env())
        expect_equal(len(intents), 1, "单步返回 Intent 应被 Saga 收集")
        expect_equal(intents[0].payload.get("text"), "ok", "Intent 内容应原样保留")

    @staticmethod
    @pytest.mark.asyncio
    async def test_intent_list_from_step_run_filters_non_intent() -> None:
        """step.run 返回 list[Intent] 应只保留 Intent 元素。."""

        def r(_env: Envelope) -> list[Any]:
            return [send_text("a"), "not-intent", send_text("b")]

        def c(_env: Envelope, _result: Any) -> None:
            pass

        s = Step(name="s", topic=None, run=r, compensate=c)
        wf = Workflow(name="mixed", steps=(s,), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        intents = await saga.run(_env())
        expect_equal(len(intents), 2, "应只保留 Intent 元素,过滤掉其他类型")
        expect_equal(intents[0].payload.get("text"), "a", "first intent 保留")
        expect_equal(intents[1].payload.get("text"), "b", "second intent 保留")


class _TestSagaStoreFailureIsolated:
    """Saga store 抛受支持异常时,不应阻塞 Saga.run。."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_store_raises_does_not_break_run() -> None:
        class _BoomStore:
            async def put(self, *args: Any, **kw: Any) -> None:
                del args, kw
                msg = "store boom"
                raise RuntimeError(msg)

        def r(_env: Envelope) -> None:
            pass

        def c(_env: Envelope, _result: Any) -> None:
            pass

        wf = Workflow(
            name="boom_store",
            steps=(Step(name="s", topic=None, run=r, compensate=c),),
            register_topics=False,
        )
        saga = Saga(workflow=wf, runner=_NoopRunner(saga_store=_BoomStore()))
        await saga.run(_env())
        expect_equal(saga.status, SagaStatus.DONE, "store 抛异常不应改变 Saga 状态")


class _TestSagaCompensationOrderEmpty:
    """所有 step 都 PENDING 时,补偿顺序应为空(无需补偿)。."""

    @staticmethod
    def test_compensation_order_picks_only_done_steps() -> None:
        def r(_env: Envelope) -> None:
            pass

        def c(_env: Envelope, _result: Any) -> None:
            pass

        s1 = Step(name="a", topic=None, run=r, compensate=c, status=StepStatus.PENDING)
        s2 = Step(name="b", topic=None, run=r, compensate=c, status=StepStatus.RUNNING)
        order = compensation_order((s1, s2))
        expect_equal(list(order), [], "无 DONE 步骤时,补偿顺序应为空")


# pytest 类名以 Test* 暴露
TestSagaCompensationFailure = _TestSagaCompensationFailure
TestSagaSyncAsyncMixed = _TestSagaSyncAsyncMixed
TestSagaReturnsIntents = _TestSagaReturnsIntents
TestSagaStoreFailureIsolated = _TestSagaStoreFailureIsolated
TestSagaCompensationOrderEmpty = _TestSagaCompensationOrderEmpty

# 避免 ruff/pyrefly 把 false 视为 unused
_ = expect_false
_ = expect_in
