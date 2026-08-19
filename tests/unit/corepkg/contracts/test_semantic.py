# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Semantic Topic 与 TopicRegistry 测试.

测试场景:
- 正常: topic_from_type/topic_from_event 创建 SemanticTopic
- 状态: TopicRegistry 订阅/取消订阅/查询
- 边界: 空 type、未知 topic
- 暗场景: 重复订阅去重
"""

from __future__ import annotations

from corepkg.contracts.semantic import (
    SemanticTopic,
    TopicRegistry,
    IntentAction,
    EventAction,
    topic_from_type,
    topic_from_event,
)


class TestSemanticTopic:
    """SemanticTopic 创建."""

    @staticmethod
    def test_topic_from_type() -> None:
        """type 字符串 → SemanticTopic(kind="intent")."""
        topic = topic_from_type("order.query")
        assert topic.kind == "intent"
        assert topic.version == 1
        assert topic.action == "order.query"

    @staticmethod
    def test_topic_from_type_empty() -> None:
        """空 type → IntentAction.UNKNOWN."""
        topic = topic_from_type("")
        assert topic.action == "unknown"

    @staticmethod
    def test_topic_from_event() -> None:
        """事件 action → SemanticTopic(kind="event")."""
        topic = topic_from_event("handler.failed")
        assert topic.kind == "event"
        assert topic.version == 1
        assert topic.action == "handler.failed"

    @staticmethod
    def test_topic_equality() -> None:
        """相同字段的 SemanticTopic 相等."""
        a = SemanticTopic(kind="intent", version=1, action="order.query")
        b = SemanticTopic(kind="intent", version=1, action="order.query")
        assert a == b

    @staticmethod
    def test_topic_inequality() -> None:
        """不同 action 的 SemanticTopic 不相等."""
        a = SemanticTopic(kind="intent", version=1, action="order.query")
        b = SemanticTopic(kind="intent", version=1, action="order.help")
        assert a != b

    @staticmethod
    def test_topic_is_frozen() -> None:
        """SemanticTopic 是 frozen, 不可修改."""
        topic = SemanticTopic(kind="intent", version=1, action="order.query")
        import pytest
        with pytest.raises(AttributeError, match="immutable"):
            topic.action = "other"  # type: ignore[misc]


class TestTopicRegistry:
    """TopicRegistry 订阅管理."""

    @staticmethod
    def test_subscribe_and_query() -> None:
        """订阅后可以查询 subscribers."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _handler() -> None:
            pass

        registry.subscribe(topic, _handler)
        subs = registry.subscribers(topic)
        assert len(subs) == 1
        assert subs[0] is _handler

    @staticmethod
    def test_unsubscribe() -> None:
        """取消订阅后 subscribers 为空."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _handler() -> None:
            pass

        registry.subscribe(topic, _handler)
        registry.unsubscribe(topic, _handler)
        assert len(registry.subscribers(topic)) == 0

    @staticmethod
    def test_unsubscribe_nonexistent() -> None:
        """取消不存在的订阅是 no-op."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _handler() -> None:
            pass

        registry.unsubscribe(topic, _handler)  # 不应抛异常

    @staticmethod
    def test_subscribers_returns_copy() -> None:
        """subscribers() 返回拷贝, 修改不影响内部."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _handler() -> None:
            pass

        registry.subscribe(topic, _handler)
        subs = registry.subscribers(topic)
        subs.clear()  # 修改拷贝
        assert len(registry.subscribers(topic)) == 1, "修改拷贝不影响内部"

    @staticmethod
    def test_duplicate_subscribe_is_idempotent() -> None:
        """重复订阅同一 handler 去重."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _handler() -> None:
            pass

        registry.subscribe(topic, _handler)
        registry.subscribe(topic, _handler)
        assert len(registry.subscribers(topic)) == 1

    @staticmethod
    def test_multiple_handlers_same_topic() -> None:
        """同一 topic 可以有多个 handler."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _h1() -> None:
            pass

        def _h2() -> None:
            pass

        registry.subscribe(topic, _h1)
        registry.subscribe(topic, _h2)
        assert len(registry.subscribers(topic)) == 2

    @staticmethod
    def test_clear() -> None:
        """clear() 清空所有订阅."""
        registry = TopicRegistry()
        topic = topic_from_type("order.query")

        def _handler() -> None:
            pass

        registry.subscribe(topic, _handler)
        registry.clear()
        assert len(registry.subscribers(topic)) == 0

    @staticmethod
    def test_reset_singleton() -> None:
        """reset() 清空全局单例."""
        TopicRegistry.reset()
        instance = TopicRegistry.instance()
        topic = topic_from_type("test")
        assert len(instance.subscribers(topic)) == 0
        TopicRegistry.reset()  # 清理

    @staticmethod
    def test_instance_returns_singleton() -> None:
        """instance() 返回同一单例."""
        TopicRegistry.reset()
        a = TopicRegistry.instance()
        b = TopicRegistry.instance()
        assert a is b
        TopicRegistry.reset()


class TestEventAction:
    """EventAction 常量."""

    @staticmethod
    def test_handler_failed() -> None:
        assert EventAction.HANDLER_FAILED == "handler.failed"

    @staticmethod
    def test_intent_raised() -> None:
        assert EventAction.INTENT_RAISED == "intent.raised"

    @staticmethod
    def test_message_delivered() -> None:
        assert EventAction.MESSAGE_DELIVERED == "message.delivered"

    @staticmethod
    def test_rate_limit_exceeded() -> None:
        assert EventAction.RATE_LIMIT_EXCEEDED == "rate_limit.exceeded"