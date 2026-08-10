# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""core/semantic.py 测试.

- SemanticTopic 数据契约
- IntentAction / EventAction 命名空间常量
- topic_from_type 映射(含未知 type 走 UNKNOWN)
- topic_from_event 构造 event topic
- TopicRegistry 全局单例 + 基础 CRUD + 测试隔离(reset / clear)
- Envelope.topic 字段可被设置与默认 None
"""

from __future__ import annotations

import pytest
from msgspec import structs

from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef
from corepkg.contracts.semantic import (
    EventAction,
    IntentAction,
    SemanticTopic,
    TopicRegistry,
    topic_from_event,
    topic_from_type,
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_is_not,
    expect_none,
    expect_not_none,
)

# ---------------------------------------------------------------------------
# SemanticTopic 数据契约
# ---------------------------------------------------------------------------


class _TestSemanticTopic:
    @staticmethod
    def test_intent_topic_construction() -> None:
        t = SemanticTopic(kind="intent", version=1, action="order.query")
        expect_equal(t.kind, "intent", 't.kind == "intent"')
        expect_equal(t.version, 1, "t.version == 1")
        expect_equal(t.action, "order.query", 't.action == "order.query"')

    @staticmethod
    def test_event_topic_construction() -> None:
        t = SemanticTopic(kind="event", version=1, action=EventAction.HANDLER_FAILED)
        expect_equal(t.kind, "event", 't.kind == "event"')
        expect_equal(t.action, EventAction.HANDLER_FAILED, "t.action == EventAction.HANDLER_FAILED")

    @staticmethod
    def test_frozen() -> None:
        t = SemanticTopic(kind="intent", version=1, action="x")
        with pytest.raises(AttributeError, match="immutable type"):
            t.action = "y"  # type: ignore[misc]

    @staticmethod
    def test_equality() -> None:
        a = SemanticTopic(kind="intent", version=1, action="x")
        b = SemanticTopic(kind="intent", version=1, action="x")
        expect_equal(a, b, "a == b")

    @staticmethod
    def test_hashable() -> None:
        a = SemanticTopic(kind="intent", version=1, action="x")
        b = SemanticTopic(kind="intent", version=1, action="x")
        expect_equal({a, b}, {a}, f"{a, b} == {a}")


# ---------------------------------------------------------------------------
# IntentAction / EventAction 命名空间常量
# ---------------------------------------------------------------------------


class _TestIntentActionConstants:
    @staticmethod
    def test_order_actions() -> None:
        expect_equal(
            IntentAction.ORDER_QUERY, "order.query", 'IntentAction.ORDER_QUERY == "order.query"'
        )
        expect_equal(
            IntentAction.ORDER_HELP, "order.help", 'IntentAction.ORDER_HELP == "order.help"'
        )
        expect_equal(
            IntentAction.ORDER_ISSUE, "order.issue", 'IntentAction.ORDER_ISSUE == "order.issue"'
        )

    @staticmethod
    def test_ops_actions() -> None:
        expect_equal(IntentAction.URGENT, "urgent", 'IntentAction.URGENT == "urgent"')
        expect_equal(IntentAction.SWAP, "swap", 'IntentAction.SWAP == "swap"')
        expect_equal(
            IntentAction.ONCALL_TODAY, "oncall.today", 'IntentAction.ONCALL_TODAY == "oncall.today"'
        )

    @staticmethod
    def test_infra_actions() -> None:
        expect_equal(IntentAction.TICK_FIRE, "tick.fire", 'IntentAction.TICK_FIRE == "tick.fire"')
        expect_equal(
            IntentAction.ERP_MESSAGE, "erp.message", 'IntentAction.ERP_MESSAGE == "erp.message"'
        )
        expect_equal(
            IntentAction.DINGTALK_MESSAGE,
            "dingtalk.message",
            'IntentAction.DINGTALK_MESSAGE == "dingtalk.message"',
        )

    @staticmethod
    def test_unknown_fallback() -> None:
        expect_equal(IntentAction.UNKNOWN, "unknown", 'IntentAction.UNKNOWN == "unknown"')


class _TestEventActionConstants:
    @staticmethod
    def test_handler_failed() -> None:
        expect_equal(
            EventAction.HANDLER_FAILED,
            "handler.failed",
            'EventAction.HANDLER_FAILED == "handler.failed"',
        )

    @staticmethod
    def test_intent_raised() -> None:
        expect_equal(
            EventAction.INTENT_RAISED,
            "intent.raised",
            'EventAction.INTENT_RAISED == "intent.raised"',
        )

    @staticmethod
    def test_message_delivered() -> None:
        expect_equal(
            EventAction.MESSAGE_DELIVERED,
            "message.delivered",
            'EventAction.MESSAGE_DELIVERED == "message.delivered"',
        )

    @staticmethod
    def test_rate_limit_exceeded() -> None:
        expect_equal(
            EventAction.RATE_LIMIT_EXCEEDED,
            "rate_limit.exceeded",
            'EventAction.RATE_LIMIT_EXCEEDED == "rate_limit.exceeded"',
        )


# ---------------------------------------------------------------------------
# topic_from_type 映射
# ---------------------------------------------------------------------------


class _TestTopicFromType:
    @pytest.mark.parametrize(
        ("type_str", "expected_action"),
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
    @staticmethod
    def test_known_types_map_to_intent_action(
        type_str: str,
        expected_action: str,
    ) -> None:
        t = topic_from_type(type_str)
        expect_equal(t.kind, "intent", 't.kind == "intent"')
        expect_equal(t.version, 1, "t.version == 1")
        expect_equal(t.action, expected_action, "t.action == expected_action")

    @staticmethod
    def test_empty_string_maps_to_unknown() -> None:
        t = topic_from_type("")
        expect_equal(t.action, IntentAction.UNKNOWN, "t.action == IntentAction.UNKNOWN")
        expect_equal(t.kind, "intent", 't.kind == "intent"')

    @staticmethod
    def test_none_equivalent_maps_to_unknown() -> None:
        # type_str 是 str 类型,但实际值可能是 None 走默认,这里走空串模拟
        t = topic_from_type("")
        expect_equal(t.action, IntentAction.UNKNOWN, "t.action == IntentAction.UNKNOWN")

    @staticmethod
    def test_unknown_type_maps_to_unknown() -> None:
        t = topic_from_type("some.unknown.thing")
        expect_equal(t.action, IntentAction.UNKNOWN, "t.action == IntentAction.UNKNOWN")

    @staticmethod
    def test_garbage_type_maps_to_unknown() -> None:
        t = topic_from_type("!@#$%^&*()")
        expect_equal(t.action, IntentAction.UNKNOWN, "t.action == IntentAction.UNKNOWN")


# ---------------------------------------------------------------------------
# topic_from_event
# ---------------------------------------------------------------------------


class _TestTopicFromEvent:
    @staticmethod
    def test_event_topic_kind() -> None:
        t = topic_from_event(EventAction.HANDLER_FAILED)
        expect_equal(t.kind, "event", 't.kind == "event"')
        expect_equal(t.action, EventAction.HANDLER_FAILED, "t.action == EventAction.HANDLER_FAILED")

    @staticmethod
    def test_event_topic_version() -> None:
        t = topic_from_event("custom.event")
        expect_equal(t.version, 1, "t.version == 1")


# ---------------------------------------------------------------------------
# TopicRegistry 全局单例
# ---------------------------------------------------------------------------


class _TestTopicRegistrySingleton:
    @staticmethod
    def setup_method() -> None:
        TopicRegistry.reset()

    @staticmethod
    def teardown_method() -> None:
        TopicRegistry.reset()

    @staticmethod
    def test_global_returns_same_instance() -> None:
        a = TopicRegistry.instance()
        b = TopicRegistry.instance()
        expect_is(a, b, "全局注册表应返回同一实例")

    @staticmethod
    def test_reset_clears_instance() -> None:
        a = TopicRegistry.instance()
        TopicRegistry.reset()
        b = TopicRegistry.instance()
        expect_is_not(a, b, "注册表实例应彼此独立")

    @staticmethod
    def test_default_construction_independent() -> None:
        a = TopicRegistry()
        b = TopicRegistry()
        expect_is_not(a, b, "注册表实例应彼此独立")
        expect_equal(
            a.subscribers(SemanticTopic(kind="intent", version=1, action="x")),
            [],
            'a.subscribers(SemanticTopic(kind="intent", version=1, action="x")) == []',
        )


class _TestTopicRegistryCRUD:
    @staticmethod
    def setup_method() -> None:
        TopicRegistry.reset()

    @staticmethod
    def teardown_method() -> None:
        TopicRegistry.reset()

    @staticmethod
    def test_subscribe_and_retrieve() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="test.action")

        def handler(_env: Envelope) -> None:
            return None

        reg.subscribe(t, handler)
        expect_equal(reg.subscribers(t), [handler], "reg.subscribers(t) == [handler]")

    @staticmethod
    def test_subscribe_multiple_handlers_same_topic() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")

        def h1(_env: Envelope) -> None:
            return None

        def h2(_env: Envelope) -> None:
            return None

        reg.subscribe(t, h1)
        reg.subscribe(t, h2)
        expect_equal(reg.subscribers(t), [h1, h2], "reg.subscribers(t) == [h1, h2]")

    @staticmethod
    def test_subscribers_returns_copy() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")

        def h(_env: Envelope) -> None:
            return None

        reg.subscribe(t, h)
        result = reg.subscribers(t)
        result.clear()
        # 内部 state 不应被外部修改
        expect_equal(reg.subscribers(t), [h], "reg.subscribers(t) == [h]")

    @staticmethod
    def test_unsubscribe_existing() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")

        def h(_env: Envelope) -> None:
            return None

        reg.subscribe(t, h)
        reg.unsubscribe(t, h)
        expect_equal(reg.subscribers(t), [], "reg.subscribers(t) == []")

    @staticmethod
    def test_unsubscribe_nonexistent_topic_no_error() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")

        def h(_env: Envelope) -> None:
            return None

        # 不 subscribe,直接 unsubscribe 也不抛
        reg.unsubscribe(t, h)
        expect_equal(reg.subscribers(t), [], "reg.subscribers(t) == []")

    @staticmethod
    def test_unsubscribe_unknown_handler_no_error() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="x")

        def h1(_env: Envelope) -> None:
            return None

        def h2(_env: Envelope) -> None:
            return None

        reg.subscribe(t, h1)
        reg.unsubscribe(t, h2)  # h2 没注册,ValueError 被吞
        expect_equal(reg.subscribers(t), [h1], "reg.subscribers(t) == [h1]")

    @staticmethod
    def test_clear_removes_all() -> None:
        reg = TopicRegistry()
        t1 = SemanticTopic(kind="intent", version=1, action="a")
        t2 = SemanticTopic(kind="event", version=1, action="b")
        reg.subscribe(t1, lambda _env: None)
        reg.subscribe(t2, lambda _env: None)
        reg.clear()
        expect_equal(reg.subscribers(t1), [], "reg.subscribers(t1) == []")
        expect_equal(reg.subscribers(t2), [], "reg.subscribers(t2) == []")

    @staticmethod
    def test_unknown_topic_returns_empty() -> None:
        reg = TopicRegistry()
        t = SemanticTopic(kind="intent", version=1, action="never.registered")
        expect_equal(reg.subscribers(t), [], "reg.subscribers(t) == []")


# ---------------------------------------------------------------------------
# Envelope.topic 集成
# ---------------------------------------------------------------------------


class _TestEnvelopeTopic:
    @staticmethod
    def test_default_topic_is_none() -> None:
        env = Envelope(type="order.query")
        expect_none(env.topic, "env.topic is None")

    @staticmethod
    def test_topic_can_be_set() -> None:
        t = topic_from_type("order.query")
        env = Envelope(type="order.query", meta=SemanticMeta(topic=t))
        expect_not_none(env.topic, "Envelope 应保留语义主题")
        expect_equal(env.topic.action, "order.query", 'env.topic.action == "order.query"')

    @staticmethod
    def test_topic_survives_replace() -> None:
        t = topic_from_type("urgent")
        env = Envelope(type="urgent", meta=SemanticMeta(topic=t))
        # frozen dataclass 的 with_match 不改 topic
        env2 = env.with_match(None)
        expect_equal(env2.topic, t, "env2.topic == t")

    @staticmethod
    def test_meta_field_at_end() -> None:
        # PR-3: topic 已挪入 meta, 新的结构约束是 meta 在末尾字段.
        fs = structs.fields(Envelope)
        expect_equal(fs[-1].name, "meta", 'fs[-1].name == "meta"')

    @staticmethod
    def test_topic_with_source_ref() -> None:
        t = topic_from_type("dingtalk.message")
        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello",
            meta=SemanticMeta(topic=t),
        )
        expect_not_none(env.source, "Envelope 应保留来源信息")
        expect_equal(env.source.name, "bot1", 'env.source.name == "bot1"')
        expect_not_none(env.topic, "Envelope 应保留语义主题")
        expect_equal(env.topic.action, "dingtalk.message", 'env.topic.action == "dingtalk.message"')


TestEnvelopeTopic = _TestEnvelopeTopic
TestEventActionConstants = _TestEventActionConstants
TestIntentActionConstants = _TestIntentActionConstants
TestSemanticTopic = _TestSemanticTopic
TestTopicFromEvent = _TestTopicFromEvent
TestTopicFromType = _TestTopicFromType
TestTopicRegistryCRUD = _TestTopicRegistryCRUD
TestTopicRegistrySingleton = _TestTopicRegistrySingleton
