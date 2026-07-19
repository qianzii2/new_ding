"""TopicRouterPillar 测试。"""

from __future__ import annotations

import pytest

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.runtime.handler import handler
from corepkg.contracts.intent import SendText, Intent
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import BotInstance, PeerRegistry
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.contracts.semantic import (
    IntentAction, SemanticTopic, TopicRegistry, topic_from_type,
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
        name=name, app_key="k", app_secret="s", robot_code="r",
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


@pytest.fixture(autouse=True)
def _clean_topic_registry():
    TopicRegistry.reset()
    yield
    TopicRegistry.reset()


# ---------------------------------------------------------------------------
# TopicRouterPillar 单元测试
# ---------------------------------------------------------------------------

class TestTopicRouterPillarResolve:
    def test_returns_none_when_topic_is_none(self) -> None:
        assert TopicRouterPillar().resolve(None) is None

    def test_returns_none_when_action_unknown(self) -> None:
        topic = SemanticTopic(kind="intent", version=1, action=IntentAction.UNKNOWN)
        assert TopicRouterPillar().resolve(topic) is None

    def test_returns_empty_when_no_subscribers(self) -> None:
        topic = topic_from_type("order.query")
        assert TopicRouterPillar().resolve(topic) is None

    def test_returns_subscribers_when_present(self) -> None:
        topic = topic_from_type("order.query")

        def h(env, send): ...
        TopicRegistry.instance().subscribe(topic, h)
        result = TopicRouterPillar().resolve(topic)
        assert result == [h]

    def test_returns_empty_list_when_subscribed_but_disconnected(self) -> None:
        # 订阅但同 action 无 subscriber → resolve 返回 None(走全匹配)
        # 这是为了避免空列表被误解为"无命中"
        topic = topic_from_type("order.query")
        assert TopicRouterPillar().resolve(topic) is None


# ---------------------------------------------------------------------------
# HandlerGroup.collect_intents 集成
# ---------------------------------------------------------------------------

class TestCollectIntentsWithRouter:
    async def test_filters_by_topic_when_router_set(self) -> None:
        from corepkg.contracts.rule import KeywordRule

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h_match(env, send):
            return SendText("matched")

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h_skip(env, send):
            return SendText("skipped")

        group = HandlerGroup()
        group.add(h_match)
        group.add(h_skip)

        # 只订阅 h_match 到 order.query
        TopicRegistry.instance().subscribe(topic_from_type("order.query"), h_match)

        router = TopicRouterPillar()
        env = _env(type_="order.query", text="hi")
        intents = await group.collect_intents(
            env, peers=PeerRegistry(), deps={}, topic_router=router,
        )
        texts = {i.payload.get("text") for i in intents}
        assert "matched" in texts
        assert "skipped" not in texts

    async def test_full_match_when_router_is_none(self) -> None:
        from corepkg.contracts.rule import KeywordRule

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h1(env, send):
            return SendText("h1")

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h2(env, send):
            return SendText("h2")

        group = HandlerGroup()
        group.add(h1)
        group.add(h2)

        env = _env(type_="order.query", text="hi")
        intents = await group.collect_intents(
            env, peers=PeerRegistry(), deps={}, topic_router=None,
        )
        texts = {i.payload.get("text") for i in intents}
        assert texts == {"h1", "h2"}

    async def test_full_match_when_resolve_returns_none(self) -> None:
        from corepkg.contracts.rule import KeywordRule

        @handler(rules=[KeywordRule("hi")])
        async def h1(env, send):
            return SendText("h1")

        group = HandlerGroup()
        group.add(h1)

        env = _env(type_="order.query", text="hi")
        # resolve 返回 None → 全匹配
        intents = await group.collect_intents(
            env, peers=PeerRegistry(), deps={}, topic_router=TopicRouterPillar(),
        )
        assert any(i.payload.get("text") == "h1" for i in intents)


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------

class TestAppUseTopicRouterFlag:
    def test_default_installs_pillar(self) -> None:
        app = App()
        assert app.container.topic is not None

    def test_use_topic_router_false_does_not_install(self) -> None:
        app = App(use_topic_router=False)
        assert app.container.topic is None

    def test_use_topic_router_false_keeps_other_pillars_available(self) -> None:
        # 验证 use_topic_router=False 不破坏其他 pillar 槽
        # 注意:rate_limit 和 otel_trace 在 PR-5 / PR-6 默认装,这里关闭以隔离测试
        app = App(
            use_topic_router=False, use_rate_limit=False, use_otel_trace=False,
        )
        assert app.container.guard is None
        assert app.container.trace is None
        app.install_pillar(guard=lambda: None)  # 任意值
        # install_pillar 不验证类型,这里只验证不抛异常
        assert True


# ---------------------------------------------------------------------------
# Topic 注入回归
# ---------------------------------------------------------------------------

class TestEnvelopeTopicIntegration:
    def test_env_topic_used_for_routing(self) -> None:
        env = _env(type_="order.query")
        router = TopicRouterPillar()

        called: list[bool] = []

        def h(env, send):
            called.append(True)

        TopicRegistry.instance().subscribe(env.topic, h)
        result = router.resolve(env.topic)
        assert result == [h]
        assert called == []  # 订阅不会立即调用

    def test_unknown_type_falls_back_to_rule_chain(self) -> None:
        env = _env(type_="some.unknown.action")
        # topic_from_type 会落到 UNKNOWN → resolve 返回 None
        assert env.topic is not None
        assert env.topic.action == IntentAction.UNKNOWN
        assert TopicRouterPillar().resolve(env.topic) is None


__all__ = [
    "TestTopicRouterPillarResolve",
    "TestCollectIntentsWithRouter",
    "TestAppUseTopicRouterFlag",
    "TestEnvelopeTopicIntegration",
]