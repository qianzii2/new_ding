"""Saga / Workflow / Step 单元测试(PR-14)。"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceRef, SourceKind
from corepkg.orchestration import Saga, SagaStatus, Step, StepStatus, workflow, Workflow
from corepkg.orchestration.compensation import compensation_order
from corepkg.contracts.semantic import topic_from_type, TopicRegistry


def _env() -> Envelope:
    return Envelope(type="order.query", source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"))


class _NoopRunner:
    """Saga.runner stub,提供 saga_store 属性。"""

    def __init__(self, store=None) -> None:
        self.saga_store = store


class TestStepLifecycle:
    def test_step_init_status_pending(self) -> None:
        async def _r(env):
            return None

        async def _c(env, result):
            return None

        s = Step(name="a", topic=None, run=_r, compensate=_c)
        assert s.status == StepStatus.PENDING
        assert s.result is None
        assert s.error is None


class TestSagaSerialExecution:
    @pytest.mark.asyncio
    async def test_all_steps_done(self) -> None:
        log: list[str] = []

        async def r1(env):
            log.append("r1")
            return "r1_res"

        async def r2(env):
            log.append("r2")
            return None

        async def comp(env, result):
            log.append(f"comp:{result}")

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp)
        s2 = Step(name="s2", topic=None, run=r2, compensate=comp)
        wf = Workflow(name="all_done", steps=(s1, s2), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        assert saga.status == SagaStatus.DONE
        assert log == ["r1", "r2"]

    @pytest.mark.asyncio
    async def test_step_fail_triggers_compensation_in_reverse(self) -> None:
        log: list[str] = []

        async def r1(env):
            log.append("r1")
            return "r1_done"

        async def r2(env):
            log.append("r2")
            raise RuntimeError("r2 故意失败")

        async def r3(env):
            log.append("r3")  # 不应执行

        async def comp(env, result):
            log.append(f"comp:{result}")

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp)
        s2 = Step(name="s2", topic=None, run=r2, compensate=comp)
        s3 = Step(name="s3", topic=None, run=r3, compensate=comp)
        wf = Workflow(name="reverse", steps=(s1, s2, s3), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        assert log == ["r1", "r2", "comp:r1_done"]
        assert saga.status == SagaStatus.COMPENSATED

    @pytest.mark.asyncio
    async def test_first_step_fail_no_compensation(self) -> None:
        async def r1(env):
            raise RuntimeError("first fail")

        async def comp(env, result):
            raise AssertionError("不应补偿")

        s1 = Step(name="s1", topic=None, run=r1, compensate=comp)
        wf = Workflow(name="first_fail", steps=(s1,), register_topics=False)
        saga = Saga(workflow=wf, runner=_NoopRunner())
        await saga.run(_env())
        assert saga.status == SagaStatus.COMPENSATED  # 没 DONE 的 step


class TestWorkflowDecorator:
    def setup_method(self) -> None:
        TopicRegistry.reset()

    def teardown_method(self) -> None:
        TopicRegistry.reset()

    def test_workflow_decorator_collects_steps(self) -> None:
        async def r(env):
            return None

        async def c(env, result):
            return None

        topic = topic_from_type("order.query")

        @workflow(name="swap_test")
        class W:
            step_a = Step(name="a", topic=topic, run=r, compensate=c)
            step_b = Step(name="b", topic=None, run=r, compensate=c)

        wf = W.__workflow__
        assert isinstance(wf, Workflow)
        assert wf.name == "swap_test"
        assert [s.name for s in wf.steps] == ["a", "b"]

    def test_workflow_registers_topic_to_global_registry(self) -> None:
        async def r(env):
            return None

        async def c(env, result):
            return None

        topic = topic_from_type("urgent")

        @workflow(name="reg_wf")
        class W:
            step_a = Step(name="a", topic=topic, run=r, compensate=c)

        subs = TopicRegistry.instance().subscribers(topic)
        assert subs == [W.__workflow__]

    def test_workflow_register_topics_false(self) -> None:
        async def r(env):
            return None

        async def c(env, result):
            return None

        topic = topic_from_type("oncall.today")

        @workflow(name="no_reg", register_topics=False)
        class W:
            step_a = Step(name="a", topic=topic, run=r, compensate=c)

        subs = TopicRegistry.instance().subscribers(topic)
        assert W.__workflow__ not in subs


class TestCompensationOrder:
    def test_picks_done_steps_reversed(self) -> None:
        async def r(env):
            return None

        async def c(env, result):
            return None

        s1 = Step(name="a", topic=None, run=r, compensate=c, status=StepStatus.DONE)
        s2 = Step(name="b", topic=None, run=r, compensate=c, status=StepStatus.DONE)
        s3 = Step(name="c", topic=None, run=r, compensate=c, status=StepStatus.FAILED)
        order = compensation_order((s1, s2, s3))
        assert [s.name for s in order] == ["b", "a"]


class TestSagaWithMemoryStore:
    @pytest.mark.asyncio
    async def test_saga_persists_step_status(self) -> None:
        from adapters.workflows import MemorySagaStore

        async def r1(env):
            return "x"

        async def r2(env):
            return None

        async def c(env, result):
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
        saga = Saga(workflow=wf, runner=_NoopRunner(store=store))
        await saga.run(_env())
        item = await store.get(saga.saga_id)
        assert item is not None
        assert item["workflow_name"] == "with_store"
        assert [s["name"] for s in item["steps"]] == ["a", "b"]
        assert all(s["status"] == "done" for s in item["steps"])


class TestHandlerWithWorkflowFlag:
    def test_handler_decorator_rejects_invalid_workflow_config(self) -> None:
        from corepkg.contracts.rule import RegexRule
        from corepkg.runtime.handler import handler

        with pytest.raises(ValueError, match="block 必须为 True"):
            handler(
                rules=[RegexRule(r".*")],
                block=False,
                is_workflow=True,
                workflow_name="x",
            )

        with pytest.raises(ValueError, match="必须提供 workflow_name"):
            handler(
                rules=[RegexRule(r".*")],
                is_workflow=True,
            )

    def test_handler_accepts_workflow_config(self) -> None:
        from corepkg.contracts.rule import RegexRule
        from corepkg.runtime.handler import handler

        @handler(
            rules=[RegexRule(r".*")],
            is_workflow=True,
            workflow_name="swap_test",
        )
        async def h(env, send):
            return None

        spec = h.__handler_spec__
        assert spec.is_workflow is True
        assert spec.workflow_name == "swap_test"
        assert spec.block is True