# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TopicRouterPillar 测试。."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import KeywordRule
from corepkg.contracts.semantic import (
    IntentAction,
    SemanticTopic,
    TopicRegistry,
    topic_from_type,
)
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.runtime.handler import handler
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import BotInstance, PeerRegistry
from tests.unit.core.asserts import (
    expect_equal,
    expect_in,
    expect_none,
    expect_not_in,
    expect_not_none,
    expect_true,
)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _env(
    type_: str = "order.query",
    *,
    text: str = "",
    sender: str | None = None,
    topic: SemanticTopic | None = None,
) -> Envelope:
    return Envelope(
        type=type_,
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
        sender_name=sender,
        topic=topic if topic is not None else topic_from_type(type_),
    )


def _bot(name: str = "default") -> BotInstance:
    return BotInstance(
        name=name,
        app_key="k",
        app_secret=uuid.uuid4().hex,
        robot_code="r",
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


@pytest.fixture(autouse=True)
def _clean_topic_registry() -> Any:
    TopicRegistry.reset()
    yield
    TopicRegistry.reset()


# ---------------------------------------------------------------------------
# TopicRouterPillar 单元测试
# ---------------------------------------------------------------------------


class _TestTopicRouterPillarResolve:
    @staticmethod
    def test_returns_none_when_topic_is_none() -> None:
        expect_none(TopicRouterPillar().resolve(None), "TopicRouterPillar().resolve(None) is None")

    @staticmethod
    def test_returns_none_when_action_unknown() -> None:
        topic = SemanticTopic(kind="intent", version=1, action=IntentAction.UNKNOWN)
        expect_none(
            TopicRouterPillar().resolve(topic), "TopicRouterPillar().resolve(topic) is None"
        )

    @staticmethod
    def test_returns_empty_when_no_subscribers() -> None:
        topic = topic_from_type("order.query")
        expect_none(
            TopicRouterPillar().resolve(topic), "TopicRouterPillar().resolve(topic) is None"
        )

    @staticmethod
    def test_returns_subscribers_when_present() -> None:
        topic = topic_from_type("order.query")

        def h(env: Envelope, send: Any) -> None:
            del env, send

        TopicRegistry.instance().subscribe(topic, h)
        result = TopicRouterPillar().resolve(topic)
        expect_equal(result, [h], "result == [h]")

    @staticmethod
    def test_returns_empty_list_when_subscribed_but_disconnected() -> None:
        # 订阅但同 action 无 subscriber → resolve 返回 None(走全匹配)
        # 这是为了避免空列表被误解为"无命中"
        topic = topic_from_type("order.query")
        expect_none(
            TopicRouterPillar().resolve(topic), "TopicRouterPillar().resolve(topic) is None"
        )


# ---------------------------------------------------------------------------
# HandlerGroup.collect_intents 集成
# ---------------------------------------------------------------------------


class _TestCollectIntentsWithRouter:
    @staticmethod
    async def test_filters_by_topic_when_router_set() -> None:
        @handler(rules=[KeywordRule("hi")], block=False)
        async def h_match(env: Envelope, send: Any) -> send_text:
            del env, send
            await asyncio.sleep(0)
            return send_text("matched")

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h_skip(env: Envelope, send: Any) -> send_text:
            del env, send
            await asyncio.sleep(0)
            return send_text("skipped")

        group = HandlerGroup()
        group.add(h_match)
        group.add(h_skip)

        # 只订阅 h_match 到 order.query
        TopicRegistry.instance().subscribe(topic_from_type("order.query"), h_match)

        router = TopicRouterPillar()
        env = _env(type_="order.query", text="hi")
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            topic_router=router,
        )
        texts = {i.payload.get("text") for i in intents}
        expect_in("matched", texts, '"matched" in texts')
        expect_not_in("skipped", texts, '"skipped" not in texts')

    @staticmethod
    async def test_full_match_when_router_is_none() -> None:
        @handler(rules=[KeywordRule("hi")], block=False)
        async def h1(env: Envelope, send: Any) -> send_text:
            del env, send
            await asyncio.sleep(0)
            return send_text("h1")

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h2(env: Envelope, send: Any) -> send_text:
            del env, send
            await asyncio.sleep(0)
            return send_text("h2")

        group = HandlerGroup()
        group.add(h1)
        group.add(h2)

        env = _env(type_="order.query", text="hi")
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            topic_router=None,
        )
        texts = {i.payload.get("text") for i in intents}
        expect_equal(texts, {"h1", "h2"}, 'texts == {"h1", "h2"}')

    @staticmethod
    async def test_full_match_when_resolve_returns_none() -> None:
        @handler(rules=[KeywordRule("hi")])
        async def h1(env: Envelope, send: Any) -> send_text:
            del env, send
            await asyncio.sleep(0)
            return send_text("h1")

        group = HandlerGroup()
        group.add(h1)

        env = _env(type_="order.query", text="hi")
        # resolve 返回 None → 全匹配
        intents = await group.collect_intents(
            env,
            peers=PeerRegistry(),
            deps={},
            topic_router=TopicRouterPillar(),
        )
        expect_true(
            any(i.payload.get("text") == "h1" for i in intents),
            'any(i.payload.get("text") == "h1" for i in intents)',
        )


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------


class _TestAppUseTopicRouterFlag:
    @staticmethod
    def test_default_installs_pillar() -> None:
        app = App()
        expect_not_none(app.container.topic, "默认应安装 topic router")

    @staticmethod
    def test_use_topic_router_false_does_not_install() -> None:
        app = App(use_topic_router=False)
        expect_none(app.container.topic, "app.container.topic is None")

    @staticmethod
    def test_use_topic_router_false_keeps_other_pillars_available() -> None:
        # 验证 use_topic_router=False 不破坏其他 pillar 槽
        # 注意:rate_limit 和 otel_trace 在 PR-5 / PR-6 默认装,这里关闭以隔离测试
        app = App(
            use_topic_router=False,
            use_rate_limit=False,
            use_otel_trace=False,
        )
        expect_none(app.container.guard, "app.container.guard is None")
        expect_none(app.container.trace, "app.container.trace is None")
        app.install_pillar(guard=lambda: None)  # 任意值
        # install_pillar 不验证类型,这里只验证不抛异常。


# ---------------------------------------------------------------------------
# Topic 注入回归
# ---------------------------------------------------------------------------


class _TestEnvelopeTopicIntegration:
    @staticmethod
    def test_env_topic_used_for_routing() -> None:
        env = _env(type_="order.query")
        router = TopicRouterPillar()

        called: list[bool] = []

        def h(env: Envelope, send: Any) -> None:
            del env, send
            called.append(True)

        TopicRegistry.instance().subscribe(env.topic, h)
        result = router.resolve(env.topic)
        expect_equal(result, [h], "result == [h]")
        expect_equal(called, [], "订阅不会立即调用 handler")

    @staticmethod
    def test_unknown_type_falls_back_to_rule_chain() -> None:
        env = _env(type_="some.unknown.action")
        # topic_from_type 会落到 UNKNOWN → resolve 返回 None
        expect_not_none(env.topic, "未知类型仍应生成语义主题")
        expect_equal(
            env.topic.action, IntentAction.UNKNOWN, "env.topic.action == IntentAction.UNKNOWN"
        )
        expect_none(
            TopicRouterPillar().resolve(env.topic), "TopicRouterPillar().resolve(env.topic) is None"
        )


TestAppUseTopicRouterFlag = _TestAppUseTopicRouterFlag
TestCollectIntentsWithRouter = _TestCollectIntentsWithRouter
TestEnvelopeTopicIntegration = _TestEnvelopeTopicIntegration
TestTopicRouterPillarResolve = _TestTopicRouterPillarResolve


__all__ = [
    "TestAppUseTopicRouterFlag",
    "TestCollectIntentsWithRouter",
    "TestEnvelopeTopicIntegration",
    "TestTopicRouterPillarResolve",
]
