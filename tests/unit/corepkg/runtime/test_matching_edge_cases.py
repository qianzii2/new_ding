# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""matching 调度异常分支与高风险路径测试."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import KeywordRule
from corepkg.contracts.semantic import IntentAction, SemanticTopic, topic_from_type
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.runtime.event import EventBus
from corepkg.runtime.handler import handler
from corepkg.runtime.matching import HOP_LIMIT, HandlerGroup
from corepkg.runtime.peer import PeerRegistry
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_in,
    expect_none,
    expect_true,
)


def _env(text: str = "hi") -> Envelope:
    return Envelope(
        type="order.query",
        msg_kind=MsgKind.TEXT,
        text=text,
        source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
    )


class _ClassifierRaises:
    """classify 会抛 ValueError,matching 应捕获并保留原 envelope。."""

    threshold: float = 0.7

    async def classify(self, env: Any) -> tuple[Any, float]:
        del env
        msg = "classifier 故意抛"
        raise ValueError(msg)


class _ClassifierReturnsNone:
    """classify 返回 (None, 0.0) 表示无候选,主题应保持 None。."""

    threshold: float = 0.7

    async def classify(self, env: Any) -> tuple[Any, float]:
        del env
        return None, 0.0


class _FakeWorkflowPillar:
    """最小 WorkflowPillar,记录被调用的 workflow_name。."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    async def dispatch_workflow(self, env: Any, workflow_name: str) -> list[Intent]:
        self.calls.append((workflow_name, env))
        return [send_text(f"workflow:{workflow_name}")]


class _TestClassifierFallback:
    @staticmethod
    async def test_classifier_raises_falls_back_to_rule_chain() -> None:
        """classifier 抛 ValueError,应保留原 envelope 的 topic,继续 Rule 链。."""

        @handler(rules=[KeywordRule("hi")])
        def hi(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("hi")]

        group = HandlerGroup()
        group.add(hi)
        env = _env(text="hi")
        original_topic = env.topic
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            classifier=_ClassifierRaises(),
        )
        expect_equal(len(intents), 1, "classifier 抛异常后仍应通过 Rule 链命中")
        # 原 envelope 的 topic 必须保持 None(不被错误注入)
        assert env.topic is original_topic
        expect_none(original_topic, "原 envelope.topic 应保持 None")

    @staticmethod
    async def test_classifier_returns_none_keeps_topic_none() -> None:
        """classifier 返回 (None, 0.0) 时不应注入 topic。."""

        @handler(rules=[KeywordRule("hi")])
        def hi(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("ok")]

        group = HandlerGroup()
        group.add(hi)
        env = _env(text="hi")
        await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            classifier=_ClassifierReturnsNone(),
        )
        expect_none(env.topic, "classifier 返回 None 时不应注入 topic")


class _TestTopicRouterEdge:
    @staticmethod
    async def test_router_returns_empty_short_circuits_to_no_match() -> None:
        """topic_router.resolve([]) 返回空列表时,所有 spec 都视为不命中,返回空 intents。."""

        @handler(rules=[KeywordRule("hi")])
        def hi(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("hit")]

        group = HandlerGroup()
        group.add(hi)

        class _RouterAlwaysEmpty:
            def resolve(self, topic: Any) -> list[Any]:
                del topic
                return []

        env = _env(text="hi")
        env = env.with_match(None)
        env = msgspec_replace_topic(env, topic_from_type("order.query"))
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            topic_router=_RouterAlwaysEmpty(),
        )
        expect_equal(intents, [], "router 返回 [] 应严格短路,返回空 intents")

    @staticmethod
    async def test_router_returns_none_falls_back_to_rule_chain() -> None:
        """topic_router.resolve 返回 None 表示不参与路由,退回 Rule 链全匹配。."""

        @handler(rules=[KeywordRule("hi")])
        def hi(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("hit")]

        group = HandlerGroup()
        group.add(hi)

        class _RouterNone:
            def resolve(self, topic: Any) -> Any:
                del topic
                return None

        env = _env(text="hi")
        env = msgspec_replace_topic(env, topic_from_type("order.query"))
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            topic_router=_RouterNone(),
        )
        expect_equal(len(intents), 1, "router 返回 None 时应退回 Rule 链")
        expect_equal(intents[0].payload["text"], "hit", "Rule 链命中应正确收集 intent")

    @staticmethod
    async def test_topic_router_default_implementation_unregistered_topic() -> None:
        """TopicRouterPillar 对未知 topic 返回 None,允许 Rule 链兜底。."""
        router = TopicRouterPillar()
        unknown_topic = SemanticTopic(kind="intent", version=1, action=IntentAction.UNKNOWN)
        expect_none(
            router.resolve(unknown_topic),
            "UNKNOWN topic 应返回 None(由 Rule 链兜底)",
        )


class _TestWorkflowPillarInjection:
    @staticmethod
    async def test_workflow_spec_without_pillar_logs_and_skips() -> None:
        """is_workflow=True 的 spec 在没有 workflow pillar 时,告警并跳过。."""

        @handler(
            rules=[KeywordRule("hi")],
            is_workflow=True,
            workflow_name="xwf",
            block=True,
        )
        def wf(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("never reached")]

        group = HandlerGroup()
        group.add(wf)
        intents = await group.collect_intents(
            _env(text="hi"),
            peers=PeerRegistry(),
            deps={},
        )
        expect_equal(intents, [], "无 workflow pillar 时应跳过 spec,不返回默认 intent")

    @staticmethod
    async def test_workflow_spec_with_pillar_invokes_named_workflow() -> None:
        """注入 workflow pillar 时,workflow_name 应被传入并返回 intents。."""
        fake = _FakeWorkflowPillar()

        @handler(
            rules=[KeywordRule("hi")],
            is_workflow=True,
            workflow_name="named_wf",
            block=True,
        )
        def wf(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("never used")]

        group = HandlerGroup()
        group.add(wf)
        env = _env(text="hi")
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            workflow=fake,
        )
        expect_equal(len(intents), 1, "workflow pillar 应执行并返回 1 条 Intent")
        expect_in("named_wf", intents[0].payload.get("text", ""), "intent 应反映 workflow 名")
        expect_equal(len(fake.calls), 1, "dispatch_workflow 应被调用 1 次")
        called_name, _ = fake.calls[0]
        expect_equal(called_name, "named_wf", "dispatch_workflow 收到的 workflow_name 应一致")


class _TestHandlerExceptionIsolated:
    @staticmethod
    async def test_handler_exception_does_not_break_chain_when_non_block() -> None:
        """非 block 模式下 handler 抛异常,其他 handler 仍应执行。."""
        errors: list[str] = []

        @handler(rules=[KeywordRule("hi")], block=False)
        def a(_env: Envelope, _send: Any) -> list[Intent]:
            msg = "boom-a"
            raise RuntimeError(msg)

        @handler(rules=[KeywordRule("hi")], block=False)
        def b(_env: Envelope, _send: Any) -> list[Intent]:
            errors.append("ok")
            return [send_text("from-b")]

        group = HandlerGroup()
        group.add(a)
        group.add(b)
        bus = EventBus()
        group._bus = bus  # type: ignore[attr-defined]
        intents = await group.collect_intents(
            _env(text="hi"),
            peers=PeerRegistry(),
            deps={},
        )
        expect_equal(errors, ["ok"], "a 抛异常后 b 应仍执行")
        expect_equal(len(intents), 1, "应收集到 b 的 Intent")
        expect_equal(intents[0].payload["text"], "from-b", "intent 应来自 b")

    @staticmethod
    async def test_handler_exception_publishes_handler_failed_event() -> None:
        """handler 抛异常时应通过 bus 发布 HandlerFailed 事件。."""
        received: list[Any] = []

        async def _sink(event: Any) -> None:
            received.append(event)

        bus = EventBus()
        bus.subscribe(
            __import__("corepkg.runtime.events", fromlist=["HandlerFailed"]).HandlerFailed, _sink
        )

        @handler(rules=[KeywordRule("hi")], block=False)
        def boom(_env: Envelope, _send: Any) -> list[Intent]:
            msg = "boom"
            raise RuntimeError(msg)

        group = HandlerGroup(bus=bus)
        group.add(boom)
        await group.collect_intents(
            _env(text="hi"),
            peers=PeerRegistry(),
            deps={},
        )
        # dispatch 是 fire-and-forget;等待短时间让 task 跑完
        for _ in range(20):
            if received:
                break
            await asyncio.sleep(0.01)
        expect_true(len(received) >= 1, "HandlerFailed 事件应被发布")
        expect_equal(received[0].handler_name, "boom", "事件应指明失败 handler 名称")

    @staticmethod
    async def test_sender_intents_failure_publishes_handler_failed() -> None:
        """handler 返回值正常,但 sender.intents() 抛异常时,应发布 HandlerFailed."""

        from corepkg.runtime.sender import Sender

        class _ExplodingSender(Sender):
            def intents(self) -> list[Intent]:  # type: ignore[override]
                msg = "intents boom"
                raise RuntimeError(msg)

        # 通过 monkey-patch Sender.__init__ 让其返回 _ExplodingSender
        import corepkg.runtime.sender as sender_module

        original_init = sender_module._Sender.__init__

        def patched_init(self: Any, **kw: Any) -> None:
            original_init(self, **kw)
            self.__class__ = _ExplodingSender  # type: ignore[assignment]

        sender_module._Sender.__init__ = patched_init  # type: ignore[assignment]

        received: list[Any] = []

        async def _sink(event: Any) -> None:
            received.append(event)

        bus = EventBus()
        from corepkg.runtime.events import HandlerFailed

        bus.subscribe(HandlerFailed, _sink)

        @handler(rules=[KeywordRule("hi")], block=False)
        def fine(_env: Envelope, _send: Any) -> list[Intent]:
            return []

        group = HandlerGroup(bus=bus)
        group.add(fine)
        try:
            await group.collect_intents(
                _env(text="hi"),
                peers=PeerRegistry(),
                deps={},
            )
            for _ in range(20):
                if received:
                    break
                await asyncio.sleep(0.01)
            expect_true(len(received) >= 1, "Sender.intents 抛异常时也应发布 HandlerFailed")
        finally:
            sender_module._Sender.__init__ = original_init  # type: ignore[assignment]


class _TestHopLimitOverride:
    @staticmethod
    async def test_hop_limit_default_blocks_at_HOP_LIMIT() -> None:
        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any) -> list[Intent]:
            return [send_text("hit")]

        group = HandlerGroup()
        group.add(fn)
        env = _env(text="hi").with_hop(HOP_LIMIT)
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
        )
        expect_equal(intents, [], "hop_count == HOP_LIMIT 应被丢弃")

    @staticmethod
    async def test_collect_intents_increments_hop_for_each_invocation() -> None:
        captured: list[int] = []

        @handler(rules=[KeywordRule("hi")], block=False)
        def a(env: Envelope, _send: Any) -> list[Intent]:
            captured.append(env.hop_count)
            return []

        @handler(rules=[KeywordRule("hi")], block=False)
        def b(env: Envelope, _send: Any) -> list[Intent]:
            captured.append(env.hop_count)
            return []

        group = HandlerGroup()
        group.add(a)
        group.add(b)
        await group.collect_intents(
            _env(text="hi"),
            peers=PeerRegistry(),
            deps={},
        )
        # 两条 handler 都被调用,hop 应都被 +1
        expect_equal(sorted(captured), [1, 1], "每条 handler 调用时 hop_count 应 +1")


def msgspec_replace_topic(env: Envelope, topic: Any) -> Envelope:
    """辅助:给 Envelope 注入 topic 字段(frozen)。"""
    import msgspec

    return msgspec.structs.replace(env, topic=topic)


# pytest.ini 的 python_classes = Test* 要求顶层 Test 前缀。
TestClassifierFallback = _TestClassifierFallback
TestTopicRouterEdge = _TestTopicRouterEdge
TestWorkflowPillarInjection = _TestWorkflowPillarInjection
TestHandlerExceptionIsolated = _TestHandlerExceptionIsolated
TestHopLimitOverride = _TestHopLimitOverride


_ = Target
_ = send_text
_ = pytest
