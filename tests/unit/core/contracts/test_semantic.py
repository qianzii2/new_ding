"""core/semantic.py 测试。

PR-1 范围:
- SemanticTopic 数据契约
- IntentAction / EventAction 命名空间常量
- topic_from_type 映射(含未知 type 走 UNKNOWN)
- topic_from_event 构造 event topic
- TopicRegistry 全局单例 + 基础 CRUD + 测试隔离(reset / clear)
- Envelope.topic 字段可被设置与默认 None
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceRef, SourceKind, MsgKind
from corepkg.contracts.semantic import (
    EventAction,
    IntentAction,
    SemanticTopic,
    TopicRegistry,
    topic_from_event,
    topic_from_type,
)


# ---------------------------------------------------------------------------
# SemanticTopic 数据契约
# ---------------------------------------------------------------------------

class TestSemanticTopic:
    def test_intent_topic_construction(self) -> None:
        t = SemanticTopic(kind="intent", version=1, action="order.query")
        assert t.kind == "intent"
        assert t.version == 1
        assert t.action == "order.query"

    def test_event_topic_construction(self) -> None:
        t = SemanticTopic(kind="event", version=1, action=EventAction.HANDLER_FAILED)
        assert t.kind == "event"
        assert t.action == EventAction.HANDLER_FAILED

    def test_frozen(self) -> None:
        t = SemanticTopic(kind="intent", version=1, action="x")
        with pytest.raises(Exception):
            t.action = "y"  # type: ignore[misc]

    def test_equality(self) -> None:
        a = SemanticTopic(kind="intent", version=1, action="x")
        b = SemanticTopic(kind="intent", version=1, action="x")
        assert a == b

    def test_hashable(self) -> None:
        a = SemanticTopic(kind="intent", version=1, action="x")
        b = SemanticTopic(kind="intent", version=1, action="x")
        assert {a, b} == {a}


# ---------------------------------------------------------------------------
# IntentAction / EventAction 命名空间常量
# ---------------------------------------------------------------------------

class TestIntentActionConstants:
    def test_order_actions(self) -> None:
        assert IntentAction.ORDER_QUERY == "order.query"
        assert IntentAction.ORDER_HELP == "order.help"
        assert IntentAction.ORDER_ISSUE == "order.issue"

    def test_ops_actions(self) -> None:
        assert IntentAction.URGENT == "urgent"
        assert IntentAction.SWAP == "swap"
        assert IntentAction.ONCALL_TODAY == "oncall.today"

    def test_infra_actions(self) -> None:
        assert IntentAction.TICK_FIRE == "tick.fire"
        assert IntentAction.ERP_MESSAGE == "erp.message"
        assert IntentAction.DINGTALK_MESSAGE == "dingtalk.message"

    def test_unknown_fallback(self) -> None:
        assert IntentAction.UNKNOWN == "unknown"


class TestEventActionConstants:
    def test_handler_failed(self) -> None:
        assert EventAction.HANDLER_FAILED == "handler.failed"

    def test_intent_raised(self) -> None:
        assert EventAction.INTENT_RAISED == "intent.raised"

    def test_message_delivered(self) -> None:
        assert EventAction.MESSAGE_DELIVERED == "message.delivered"

    def test_rate_limit_exceeded(self) -> None:
        assert EventAction.RATE_LIMIT_EXCEEDED == "rate_limit.exceeded"


# ---------------------------------------------------------------------------
# topic_from_type 映射
# ---------------------------------------------------------------------------

class TestTopicFromType:
    @pytest.mark.parametrize(
        "type_str,expected_action",
        [
            ("order.query", IntentAction.ORDER_QUERY),
            ("order.help", IntentAction.ORDER_HELP),
            ("order.issue", IntentAction.ORDER_ISSUE),
            ("urgent", IntentAction.URGENT),
            ("swap", IntentAction.SWAP),
            ("oncall.today", IntentAction.ONCALL_TODAY),
            ("tick.fire", IntentAction.TICK_FIRE),
            ("erp.message", IntentAction.ERP_MESSAGE),
            ("dingtalk.message", IntentAction.DINGTALK_MESSAGE),
        ],
    )
    def test_known_types_map_to_intent_action(
        self, type_str: str, expected_action: str,
    ) -> None:
        t = topic_from_type(type_str)
        assert t.kind == "intent"
        assert t.version == 1
        assert t.action == expected_action

    def test_empty_string_maps_to_unknown(self) -> None:
        t = topic_from_type("")
        assert t.action == IntentAction.UNKNOWN
        assert t.kind == "intent"

    def test_none_equivalent_maps_to_unknown(self) -> None:
        # type_str 是 str 类型,但实际值可能是 None 走默认,这里走空串模拟
        t = topic_from_type("")
        assert t.action == IntentAction.UNKNOWN

    def test_unknown_type_maps_to_unknown(self) -> None:
        t = topic_from_type("some.unknown.thing")
        assert t.action == IntentAction.UNKNOWN

    def test_garbage_type_maps_to_unknown(self) -> None:
        t = topic_from_type("!@#$%^&*()")
        assert t.action == IntentAction.UNKNOWN


# ---------------------------------------------------------------------------
# topic_from_event
# ---------------------------------------------------------------------------

class TestTopicFromEvent:
    def test_event_topic_kind(self) -> None:
        t = topic_from_event(EventAction.HANDLER_FAILED)
        assert t.kind == "event"
        assert t.action == EventAction.HANDLER_FAILED

    def test_event_topic_version(self) -> None:
        t = topic_from_event("custom.event")
        assert t.version == 1


# ---------------------------------------------------------------------------
# TopicRegistry 全局单例
# ---------------------------------------------------------------------------

class TestTopicRegistrySingleton:
    def setup_method(self) -> None:
        TopicRegistry.reset()

    def teardown_method(self) -> None:
        TopicRegistry.reset()

    def test_global_returns_same_instance(self) -> None:
        a = TopicRegistry.instance()
        b = TopicRegistry.instance()
        assert a is b

    def test_reset_clears_instance(self) -> None:
        a = TopicRegistry.instance()
        TopicRegistry.reset()
        b = TopicRegistry.instance()
        assert a is not b

    def test_default_construction_independent(self) -> None:
        a = TopicRegistry()
        b = TopicRegistry()
        assert a is not b
        assert a.subscribers(SemanticTopic(kind="intent", version=1, action="x")) == []


class TestTopicRegistryCRUD:
    def setup_method(self) -> None:
        TopicRegistry.reset()

    def teardown_method(self) -> None:
        TopicRegistry.reset()

    def test_subscribe_and_retrieve(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="test.action")
        handler = lambda env: None  # noqa: E731
        reg.subscribe(t, handler)
        assert reg.subscribers(t) == [handler]

    def test_subscribe_multiple_handlers_same_topic(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")
        h1 = lambda env: None  # noqa: E731
        h2 = lambda env: None  # noqa: E731
        reg.subscribe(t, h1)
        reg.subscribe(t, h2)
        assert reg.subscribers(t) == [h1, h2]

    def test_subscribers_returns_copy(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")
        h = lambda env: None  # noqa: E731
        reg.subscribe(t, h)
        result = reg.subscribers(t)
        result.clear()
        # 内部 state 不应被外部修改
        assert reg.subscribers(t) == [h]

    def test_unsubscribe_existing(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")
        h = lambda env: None  # noqa: E731
        reg.subscribe(t, h)
        reg.unsubscribe(t, h)
        assert reg.subscribers(t) == []

    def test_unsubscribe_nonexistent_topic_no_error(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")
        h = lambda env: None  # noqa: E731
        # 不 subscribe,直接 unsubscribe 也不抛
        reg.unsubscribe(t, h)
        assert reg.subscribers(t) == []

    def test_unsubscribe_unknown_handler_no_error(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")
        h1 = lambda env: None  # noqa: E731
        h2 = lambda env: None  # noqa: E731
        reg.subscribe(t, h1)
        reg.unsubscribe(t, h2)  # h2 没注册,ValueError 被吞
        assert reg.subscribers(t) == [h1]

    def test_clear_removes_all(self) -> None:
        reg = TopicRegistry()
        t1 = SemanticTopic(kind="intent", version=1, action="a")
        t2 = SemanticTopic(kind="event", version=1, action="b")
        reg.subscribe(t1, lambda env: None)
        reg.subscribe(t2, lambda env: None)
        reg.clear()
        assert reg.subscribers(t1) == []
        assert reg.subscribers(t2) == []

    def test_unknown_topic_returns_empty(self) -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="never.registered")
        assert reg.subscribers(t) == []


# ---------------------------------------------------------------------------
# Envelope.topic 集成
# ---------------------------------------------------------------------------

class TestEnvelopeTopic:
    def test_default_topic_is_none(self) -> None:
        env = Envelope(type="order.query")
        assert env.topic is None

    def test_topic_can_be_set(self) -> None:
        t = topic_from_type("order.query")
        env = Envelope(type="order.query", topic=t)
        assert env.topic is not None
        assert env.topic.action == "order.query"

    def test_topic_survives_replace(self) -> None:
        t = topic_from_type("urgent")
        env = Envelope(type="urgent", topic=t)
        # frozen dataclass 的 with_match 不改 topic
        env2 = env.with_match(None)
        assert env2.topic == t

    def test_topic_field_at_end(self) -> None:
        # 约束:topic 必须在最后一个字段位置,PR-1 文档约定
        # PR-11:Envelope 改 msgspec.Struct,改用 msgspec.structs.fields。
        from msgspec import structs
        fs = structs.fields(Envelope)
        assert fs[-1].name == "topic"

    def test_topic_with_source_ref(self) -> None:
        t = topic_from_type("dingtalk.message")
        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello",
            topic=t,
        )
        assert env.source is not None
        assert env.source.name == "bot1"
        assert env.topic is not None
        assert env.topic.action == "dingtalk.message"