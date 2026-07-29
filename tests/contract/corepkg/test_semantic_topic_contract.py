# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SemanticTopic 格式契约测试.

确认 topic_from_type / topic_from_event 的格式稳定性,
空字符串和特殊字符处理正确。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.semantic import (
    topic_from_event,
    topic_from_type,
)
from tests.contract.asserts import expect_equal, expect_false

pytestmark = pytest.mark.contract


class TestTopicFromTypeFormat:
    """topic_from_type 格式契约: 接收任意字符串并包装为 SemanticTopic."""

    @staticmethod
    def test_basic_type_format() -> None:
        """topic_from_type("order.query") 应返回 kind=intent, action=order.query 的 SemanticTopic."""
        topic = topic_from_type("order.query")
        expect_equal(topic.kind, "intent", 'kind == "intent"')
        expect_equal(topic.action, "order.query", 'action == "order.query"')

    @staticmethod
    def test_type_with_underscore() -> None:
        """下划线分隔的 type 格式."""
        topic = topic_from_type("user_profile_update")
        # 未知 action 默认回退 UNKNOWN
        expect_equal(topic.kind, "intent", "未知 type 也保持 kind=intent")

    @staticmethod
    def test_type_with_dots() -> None:
        """多层点分隔的 type 格式也走 v6 映射."""
        topic = topic_from_type("dingtalk.message")
        # dingtalk.message 在 _TYPE_TO_ACTION 里有映射
        expect_equal(topic.action, "dingtalk.message", "命中映射表")

    @staticmethod
    def test_unknown_type_falls_back_unknown() -> None:
        """未知 type 回退到 IntentAction.UNKNOWN."""
        topic = topic_from_type("completely.random.type")
        expect_equal(topic.action, "unknown", "未知 type 回退到 UNKNOWN")

    @staticmethod
    def test_empty_string_unknown() -> None:
        """空字符串也走 UNKNOWN 路径."""
        topic = topic_from_type("")
        expect_equal(topic.action, "unknown", "空字符串走 UNKNOWN")


class TestTopicFromEventFormat:
    """topic_from_event 格式契约."""

    @staticmethod
    def test_basic_event_format() -> None:
        """topic_from_event 应返回 kind=event 的 SemanticTopic."""
        topic = topic_from_event("order.created")
        expect_equal(topic.kind, "event", 'kind == "event"')
        expect_equal(topic.action, "order.created", 'action == "order.created"')

    @staticmethod
    def test_event_with_prefix() -> None:
        """带命名空间前缀的 event."""
        topic = topic_from_event("dingtalk.message.received")
        expect_equal(topic.action, "dingtalk.message.received", "命名空间格式")


class TestSemanticTopicComparison:
    """SemanticTopic 相等性契约."""

    @staticmethod
    def test_topic_equality() -> None:
        """相同 kind/version/action 的 SemanticTopic 应相等."""
        t1 = topic_from_type("order.query")
        t2 = topic_from_type("order.query")
        expect_equal(t1, t2, "相同参数的 topic 应相等")

    @staticmethod
    def test_topic_inequality() -> None:
        """不同 action 的 SemanticTopic 应不相等."""
        t1 = topic_from_type("order.query")
        t2 = topic_from_type("order.help")
        expect_false(t1 == t2, "不同 action 的 topic 应不相等")

    @staticmethod
    def test_intent_vs_event_inequality() -> None:
        """相同 action 但 kind 不同 (intent vs event) 应不相等."""
        intent_topic = topic_from_type("order.created")
        event_topic = topic_from_event("order.created")
        expect_false(intent_topic == event_topic, "kind 不同应不相等")


__all__ = [
    "TestSemanticTopicComparison",
    "TestTopicFromEventFormat",
    "TestTopicFromTypeFormat",
]
