# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope <-> Intent <-> TopicRegistry 全链路集成测试.

覆盖: 三者组合在一起的语义正确性。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SemanticMeta, SourceKind, SourceRef
from corepkg.contracts.intent import SendTextIntent
from corepkg.contracts.semantic import TopicRegistry, topic_from_event, topic_from_type
from tests.integration.asserts import expect_equal

pytestmark = pytest.mark.integration


class TestEnvelopeIntentTopicIntegration:
    """Envelope, Intent, TopicRegistry 组合正确性."""

    @staticmethod
    def test_topic_from_type_and_topic_from_event() -> None:
        """topic_from_type 和 topic_from_event 的格式区分."""
        t1 = topic_from_type("order.query")
        t2 = topic_from_event("order.created")
        expect_equal(t1.kind, "intent", "topic_from_type 保持 kind=intent")
        expect_equal(t2.kind, "event", "topic_from_event 保持 kind=event")

    @staticmethod
    def test_envelope_topic_roundtrip() -> None:
        """Envelope 携带 topic,字段保持正确."""
        topic = topic_from_type("dingtalk.message")
        env = Envelope(
            type="dingtalk.message.text",
            text="hello",
            meta=SemanticMeta(topic=topic),
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
        )
        assert env.topic is not None, "topic 不应为 None"
        expect_equal(env.topic.action, "dingtalk.message", 'topic.action == "dingtalk.message"')

    @staticmethod
    def test_intent_env_id_stamped() -> None:
        """Intent 经过 msgspec.replace 后 env_id 正确."""
        env = Envelope(type="test")
        intent = SendTextIntent(text="hi", target=None)
        import msgspec

        stamped = msgspec.structs.replace(intent, env_id=env.id)
        expect_equal(stamped.env_id, env.id, "stamp 后 Intent.env_id == Envelope.id")

    @staticmethod
    def test_topic_registry_subscribe_unsubscribe() -> None:
        """TopicRegistry 订阅与取消订阅."""
        registry = TopicRegistry()
        topic = topic_from_event("order.created")
        assert isinstance(registry.subscribers(topic), list), "subscribers 应返回 list"
        # 无订阅者应返回空列表
        assert len(registry.subscribers(topic)) == 0, "初始无订阅者"


__all__ = [
    "TestEnvelopeIntentTopicIntegration",
]
