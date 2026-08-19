# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 契约测试: 声明式意图的字段正确性、不可变性、工厂函数.

测试场景:
- 正常: 每种 Intent 类型字段正确性
- 工厂: 工厂函数创建 Intent
- 边界: 空字段默认值
- 暗场景: stamp_intent 注入逻辑
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    Intent,
    IntentKind,
    SendTextIntent,
    SendImageIntent,
    SendFileIntent,
    SendDingIntent,
    SendCardIntent,
    QueryReadStatusIntent,
    AuditLogIntent,
    RaiseCommandIntent,
    stamp_intent,
    send_text,
    send_image,
    send_file,
    send_ding,
    send_card,
    audit_log,
    raise_command,
    query_read_status,
)
from tests.conftest import (
    assert_field,
    assert_field_not,
    assert_field_truthy,
    assert_field_falsy,
    assert_intent_kind,
    assert_intent_target,
    assert_intent_no_target,
    assert_intent_trace_id,
    assert_intent_trace_id_nonempty,
)


class TestSendTextIntent:
    """SendTextIntent — 发送文本."""

    @staticmethod
    def test_create_with_factory() -> None:
        """工厂函数 send_text() 创建 Intent."""
        intent = send_text("hello", target=Target(kind="bot", name="bot1"))
        assert_intent_kind(intent, "send_text")
        assert_field(intent, "text", "hello")
        assert_intent_target(intent, "bot", "bot1")

    @staticmethod
    def test_default_at_is_empty() -> None:
        """默认 at 列表为空."""
        intent = send_text("hello")
        assert_field(intent, "at", [])

    @staticmethod
    def test_default_is_at_all_false() -> None:
        """默认 is_at_all 为 False."""
        intent = send_text("hello")
        assert_field_falsy(intent, "is_at_all")

    @staticmethod
    def test_at_users() -> None:
        """@ 指定用户."""
        intent = send_text("hello", at=["user1", "user2"])
        assert_field(intent, "at", ["user1", "user2"])

    @staticmethod
    def test_at_all() -> None:
        """@ 所有人."""
        intent = send_text("hello", is_at_all=True)
        assert_field_truthy(intent, "is_at_all")

    @staticmethod
    def test_no_target() -> None:
        """无 target 的 send_text."""
        intent = send_text("hello")
        assert_intent_no_target(intent)

    @staticmethod
    def test_trace_id_propagation() -> None:
        """trace_id 透传."""
        intent = send_text("hello", trace_id="abc-123")
        assert_intent_trace_id(intent, "abc-123")

    @staticmethod
    def test_env_id_propagation() -> None:
        """env_id 透传."""
        intent = send_text("hello", env_id="env-001")
        assert_field(intent, "env_id", "env-001")


class TestSendImageIntent:
    """SendImageIntent — 发送图片."""

    @staticmethod
    def test_create_with_factory() -> None:
        intent = send_image("https://example.com/img.png",
                            target=Target(kind="bot", name="bot1"))
        assert_intent_kind(intent, "send_image")
        assert_field(intent, "path_or_url", "https://example.com/img.png")
        assert_intent_target(intent, "bot", "bot1")

    @staticmethod
    def test_default_path_empty() -> None:
        intent = send_image("")
        assert_field(intent, "path_or_url", "")


class TestSendFileIntent:
    """SendFileIntent — 发送文件."""

    @staticmethod
    def test_create_with_factory() -> None:
        intent = send_file("/tmp/report.pdf", target=Target(kind="bot", name="bot1"))
        assert_intent_kind(intent, "send_file")
        assert_field(intent, "path", "/tmp/report.pdf")
        assert_intent_target(intent, "bot", "bot1")


class TestSendDingIntent:
    """SendDingIntent — 发送 DING 强提醒."""

    @staticmethod
    def test_create_with_factory() -> None:
        intent = send_ding(
            receivers=["user1", "user2"],
            content="紧急通知",
            target=Target(kind="bot", name="bot1"),
        )
        assert_intent_kind(intent, "send_ding")
        assert_field(intent, "receivers", ["user1", "user2"])
        assert_field(intent, "content", "紧急通知")
        assert_intent_target(intent, "bot", "bot1")

    @staticmethod
    def test_default_remind_type() -> None:
        intent = send_ding(receivers=["user1"], content="test")
        assert_field(intent, "remind_type", 1)

    @staticmethod
    def test_default_call_voice_false() -> None:
        intent = send_ding(receivers=["user1"], content="test")
        assert_field_falsy(intent, "call_voice")


class TestSendCardIntent:
    """SendCardIntent — 发送交互卡片."""

    @staticmethod
    def test_create_with_factory() -> None:
        intent = send_card(
            template_id="tpl-001",
            card_data={"title": "订单确认"},
            callback_type="STREAM",
            callback_route_key="order_confirm",
            target=Target(kind="bot", name="bot1"),
        )
        assert_intent_kind(intent, "send_card")
        assert_field(intent, "template_id", "tpl-001")
        assert_field(intent, "card_data", {"title": "订单确认"})
        assert_field(intent, "callback_type", "STREAM")
        assert_field(intent, "callback_route_key", "order_confirm")
        assert_intent_target(intent, "bot", "bot1")

    @staticmethod
    def test_default_card_data_empty() -> None:
        intent = send_card(template_id="tpl-001", card_data={})
        assert_field(intent, "card_data", {})


class TestAuditLogIntent:
    """AuditLogIntent — 审计日志."""

    @staticmethod
    def test_create_with_factory() -> None:
        intent = audit_log("order.created", order_id="12345", user="张三")
        assert_intent_kind(intent, "audit_log")
        assert intent.payload is not None
        assert intent.payload["action"] == "order.created"
        assert intent.payload["order_id"] == "12345"

    @staticmethod
    def test_target_is_none() -> None:
        """审计日志不应有 target."""
        intent = audit_log("action")
        assert_intent_no_target(intent)


class TestRaiseCommandIntent:
    """RaiseCommandIntent — 命令触发."""

    @staticmethod
    def test_create_with_factory() -> None:
        from corepkg.contracts.commands import CancelOrder
        cmd = CancelOrder(order_id="12345", reason="测试")
        intent = raise_command(cmd)
        assert_intent_kind(intent, "raise_command")
        assert intent.payload is not None
        assert "command" in intent.payload


class TestQueryReadStatusIntent:
    """QueryReadStatusIntent — 已读状态查询."""

    @staticmethod
    def test_create_with_factory() -> None:
        intent = query_read_status(
            "process-key-001",
            target=Target(kind="bot", name="bot1"),
        )
        assert_intent_kind(intent, "query_read_status")
        assert_field(intent, "process_query_key", "process-key-001")
        assert_intent_target(intent, "bot", "bot1")


class TestStampIntent:
    """stamp_intent: 注入 env_id / trace_id / fallback_target."""

    @staticmethod
    def test_stamp_env_id() -> None:
        """env_id 为空时注入."""
        intent = send_text("hello")
        stamped = stamp_intent(intent, env_id="env-001")
        assert_field(stamped, "env_id", "env-001")

    @staticmethod
    def test_stamp_does_not_overwrite_env_id() -> None:
        """env_id 已存在时不覆盖."""
        intent = send_text("hello", env_id="original")
        stamped = stamp_intent(intent, env_id="env-001")
        assert_field(stamped, "env_id", "original")

    @staticmethod
    def test_stamp_trace_id() -> None:
        """trace_id 为空时注入."""
        intent = send_text("hello")
        stamped = stamp_intent(intent, trace_id="trace-001")
        assert_intent_trace_id(stamped, "trace-001")

    @staticmethod
    def test_stamp_does_not_overwrite_trace_id() -> None:
        """trace_id 已存在时不覆盖."""
        intent = send_text("hello", trace_id="original")
        stamped = stamp_intent(intent, trace_id="trace-001")
        assert_intent_trace_id(stamped, "original")

    @staticmethod
    def test_stamp_fallback_target() -> None:
        """target 为 None 时用 fallback_target 兜底."""
        intent = send_text("hello")  # target=None
        fallback = Target(kind="bot", name="bot1")
        stamped = stamp_intent(intent, fallback_target=fallback)
        assert_intent_target(stamped, "bot", "bot1")

    @staticmethod
    def test_stamp_does_not_overwrite_existing_target() -> None:
        """target 已存在时不覆盖."""
        intent = send_text("hello", target=Target(kind="erp", name="erp1"))
        fallback = Target(kind="bot", name="bot1")
        stamped = stamp_intent(intent, fallback_target=fallback)
        assert_intent_target(stamped, "erp", "erp1")

    @staticmethod
    def test_stamp_no_changes_returns_same_instance() -> None:
        """无变更时返回原实例."""
        intent = send_text("hello", env_id="e1", trace_id="t1",
                           target=Target(kind="bot", name="bot1"))
        stamped = stamp_intent(intent, env_id="e1", trace_id="t1",
                               fallback_target=Target(kind="bot", name="bot1"))
        # 由于 frozen=True, 相同实例意味着 id 相同
        assert id(stamped) == id(intent)


class TestIntentKind:
    """IntentKind 字面量类型."""

    @staticmethod
    def test_send_text_in_kind() -> None:
        assert "send_text" in IntentKind.__args__  # type: ignore[union-attr]

    @staticmethod
    def test_send_ding_in_kind() -> None:
        assert "send_ding" in IntentKind.__args__  # type: ignore[union-attr]

    @staticmethod
    def test_audit_log_in_kind() -> None:
        assert "audit_log" in IntentKind.__args__  # type: ignore[union-attr]

    @staticmethod
    def test_raise_command_in_kind() -> None:
        assert "raise_command" in IntentKind.__args__  # type: ignore[union-attr]


class TestIntentDarkScenarios:
    """Intent 暗场景."""

    @staticmethod
    def test_send_text_with_empty_text() -> None:
        """空文本的 send_text Intent 可以正常创建."""
        intent = send_text("")
        assert_field(intent, "text", "")

    @staticmethod
    def test_intent_is_frozen() -> None:
        """Intent 是 frozen, 不可修改."""
        intent = send_text("hello")
        with pytest.raises(AttributeError, match="immutable"):
            intent.text = "world"  # type: ignore[misc]

    @staticmethod
    def test_stamp_with_empty_env_id_does_not_inject() -> None:
        """stamp_intent 传入空 env_id 时不注入."""
        intent = send_text("hello")
        stamped = stamp_intent(intent, env_id="")
        assert_field(stamped, "env_id", "")

    @staticmethod
    def test_stamp_with_none_fallback_target() -> None:
        """fallback_target 为 None 时不影响 target."""
        intent = send_text("hello")
        stamped = stamp_intent(intent, fallback_target=None)
        assert_intent_no_target(stamped)

    @staticmethod
    def test_multiple_intent_types_are_distinct() -> None:
        """不同 Intent 类型不应相等."""
        a = send_text("hello")
        b = send_image("url")
        assert a != b, "不同 Intent 类型应不相等"