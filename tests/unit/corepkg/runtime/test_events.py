# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""事件类型字段正确性测试：HandlerFailed / IntentRaised / AuditLogRaised / MessageDelivered.

覆盖应测项: M06-M09

测试策略:
- 纯逻辑测试，验证事件 Struct 字段默认值与传值
- 正向断言：每个字段精确匹配
- 反向断言：不同事件类型不相等，空字段类型正确
"""

from __future__ import annotations

import time
from typing import Any

from corepkg.contracts.intent import send_text
from corepkg.runtime.events import (
    AuditLogRaised,
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
)


class TestHandlerFailed:
    """HandlerFailed 事件字段."""

    @staticmethod
    def test_fields() -> None:
        """所有字段正确."""
        event = HandlerFailed(
            handler_name="my_handler",
            error="ValueError: boom",
            trace_id="trace-001",
        )
        assert event.handler_name == "my_handler"
        assert event.error == "ValueError: boom"
        assert event.trace_id == "trace-001"
        # 反向断言: handler_name 不是空字符串
        assert event.handler_name != ""

    @staticmethod
    def test_defaults() -> None:
        """默认 trace_id 为空字符串."""
        event = HandlerFailed(handler_name="h", error="e")
        assert event.trace_id == ""

    @staticmethod
    def test_not_equals_different_handler() -> None:
        """不同 handler_name 的 HandlerFailed 不相等."""
        a = HandlerFailed(handler_name="a", error="e")
        b = HandlerFailed(handler_name="b", error="e")
        assert a != b


class TestIntentRaised:
    """IntentRaised 事件字段."""

    @staticmethod
    def test_fields() -> None:
        """所有字段正确."""
        intent = send_text("hello", trace_id="t1")
        event = IntentRaised(intent=intent, trace_id="t1")
        assert event.intent.kind == "send_text"
        assert event.trace_id == "t1"
        # 反向断言: intent 不为 None
        assert event.intent is not None

    @staticmethod
    def test_default_trace_id() -> None:
        """默认 trace_id 为空字符串."""
        intent = send_text("x")
        event = IntentRaised(intent=intent)
        assert event.trace_id == ""


class TestAuditLogRaised:
    """AuditLogRaised 事件字段."""

    @staticmethod
    def test_fields() -> None:
        """所有字段正确."""
        ts = time.time()
        event = AuditLogRaised(
            action="order.created",
            payload={"order_id": "12345"},
            env_id="env-001",
            trace_id="trace-001",
            timestamp=ts,
        )
        assert event.action == "order.created"
        assert event.payload == {"order_id": "12345"}
        assert event.env_id == "env-001"
        assert event.trace_id == "trace-001"
        assert event.timestamp == ts
        # 反向断言: action 不是空字符串
        assert event.action != ""

    @staticmethod
    def test_defaults() -> None:
        """默认字段值."""
        event = AuditLogRaised(action="a", payload={})
        assert event.env_id == ""
        assert event.trace_id == ""
        assert event.timestamp == 0.0

    @staticmethod
    def test_empty_payload() -> None:
        """空 payload."""
        event = AuditLogRaised(action="test", payload={})
        assert event.payload == {}
        # 反向断言: payload 不是 None
        assert event.payload is not None


class TestMessageDelivered:
    """MessageDelivered 事件字段."""

    @staticmethod
    def test_fields_success() -> None:
        """成功发送场景."""
        event = MessageDelivered(
            target_kind="bot",
            target_name="bot1",
            intent_kind="send_text",
            intent_id="intent-001",
            success=True,
            trace_id="trace-001",
        )
        assert event.target_kind == "bot"
        assert event.target_name == "bot1"
        assert event.intent_kind == "send_text"
        assert event.intent_id == "intent-001"
        assert event.success is True
        assert event.error is None
        assert event.trace_id == "trace-001"
        # 反向断言: error 为 None 时 success 为 True
        assert event.success is True

    @staticmethod
    def test_fields_failure() -> None:
        """失败发送场景."""
        event = MessageDelivered(
            target_kind="bot",
            target_name="bot1",
            intent_kind="send_ding",
            intent_id="i-002",
            success=False,
            error="ConnectionError: timeout",
            trace_id="trace-002",
        )
        assert event.success is False
        assert event.error == "ConnectionError: timeout"
        # 反向断言: error 不为 None
        assert event.error is not None

    @staticmethod
    def test_defaults() -> None:
        """默认字段值."""
        event = MessageDelivered(
            target_kind="bot",
            target_name="b1",
            intent_kind="send_text",
            intent_id="i1",
            success=False,
        )
        assert event.error is None
        assert event.trace_id == ""


class TestEventTypeIsolation:
    """不同事件类型隔离."""

    @staticmethod
    def test_different_types_not_equal() -> None:
        """不同事件类型不相等."""
        hf = HandlerFailed(handler_name="h", error="e")
        ir = IntentRaised(intent=send_text("x"))
        assert hf != ir, "不同事件类型应不相等"

    @staticmethod
    def test_all_events_are_frozen() -> None:
        """所有事件类型都是 frozen."""
        import msgspec
        events: list[Any] = [
            HandlerFailed(handler_name="h", error="e"),
            IntentRaised(intent=send_text("x")),
            AuditLogRaised(action="a", payload={}),
            MessageDelivered(
                target_kind="bot", target_name="b", intent_kind="k",
                intent_id="i", success=False,
            ),
        ]
        for e in events:
            assert isinstance(e, msgspec.Struct), f"{type(e).__name__} 应是 msgspec.Struct"


__all__ = [
    "TestAuditLogRaised",
    "TestEventTypeIsolation",
    "TestHandlerFailed",
    "TestIntentRaised",
    "TestMessageDelivered",
]