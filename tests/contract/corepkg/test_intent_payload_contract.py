# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent payload 字段契约测试.

验证 SendImageIntent / SendFileIntent / AuditLogIntent 必需字段。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.intent import (
    AuditLogIntent,
    IntentKind,
    RaiseCommandIntent,
    RememberIntent,
    SendFileIntent,
    SendImageIntent,
    audit_log,
    raise_command,
    remember,
    send_file,
    send_image,
)
from tests.contract.asserts import expect_equal, expect_not_none

pytestmark = pytest.mark.contract


class TestSendImageIntentContract:
    """SendImageIntent payload 必需字段契约."""

    @staticmethod
    def test_send_image_payload_has_path() -> None:
        intent = SendImageIntent(path_or_url="https://example.com/img.png")
        expect_not_none(intent.path_or_url, "path_or_url 不应为 None")
        expect_equal(intent.kind, "send_image", 'kind == "send_image"')

    @staticmethod
    def test_factory_path_or_url() -> None:
        intent = send_image("https://example.com/img.png")
        expect_not_none(intent.path_or_url, "path_or_url 不应为 None")


class TestSendFileIntentContract:
    """SendFileIntent payload 必需字段契约."""

    @staticmethod
    def test_send_file_payload_has_path() -> None:
        intent = SendFileIntent(path="/tmp/doc.pdf")
        expect_not_none(intent.path, "path 不应为 None")
        expect_equal(intent.kind, "send_file", 'kind == "send_file"')

    @staticmethod
    def test_factory_path() -> None:
        intent = send_file("/tmp/doc.pdf")
        expect_not_none(intent.path, "path 不应为 None")


class TestAuditLogIntentContract:
    """AuditLogIntent payload 必需字段契约."""

    @staticmethod
    def test_audit_log_requires_action_via_factory() -> None:
        """audit_log factory 接受 action 位置参数."""
        intent = audit_log("user.login")
        expect_equal(intent.kind, "audit_log", 'kind == "audit_log"')
        expect_not_none(intent.payload, "payload 不应为 None")

    @staticmethod
    def test_audit_log_extra_fields() -> None:
        """audit_log 接受额外字段传递到 payload."""
        intent = audit_log("user.action", user_id="123", result="ok")
        expect_equal(intent.payload.get("action"), "user.action", "payload.action == user.action")
        expect_equal(intent.payload.get("user_id"), "123", "payload 包含 user_id")
        expect_equal(intent.payload.get("result"), "ok", "payload 包含 result")

    @staticmethod
    def test_audit_log_with_direct_payload() -> None:
        """AuditLogIntent 直接构造."""
        intent = AuditLogIntent(payload={"action": "user.login"})
        expect_not_none(intent.payload.get("action"), "payload.action 不应为 None")


class TestRememberIntentContract:
    """RememberIntent payload 契约."""

    @staticmethod
    def test_remember_via_factory() -> None:
        """Remember factory 接受 key/value."""
        intent = remember(key="order_id", value="12345")
        expect_equal(intent.payload.get("key"), "order_id", "payload.key == order_id")
        expect_equal(intent.payload.get("value"), "12345", "payload.value == 12345")

    @staticmethod
    def test_remember_ttl() -> None:
        """Remember 接受 ttl."""
        intent = remember(key="k", value="v", ttl=300)
        expect_equal(intent.payload.get("ttl"), 300, "payload.ttl == 300")

    @staticmethod
    def test_remember_via_payload() -> None:
        """RememberIntent 直接构造 with payload."""
        intent = RememberIntent(payload={"key": "k", "value": "v"})
        expect_equal(intent.payload.get("key"), "k", "payload.key == k")


class TestRaiseCommandIntentContract:
    """RaiseCommandIntent payload 契约."""

    @staticmethod
    def test_raise_command_via_factory() -> None:
        """raise_command factory 接受 cmd 位置参数."""
        cmd_obj = {"type": "cancel_order", "id": "123"}
        intent = raise_command(cmd_obj)
        expect_equal(intent.kind, "raise_command", 'kind == "raise_command"')
        expect_not_none(intent.payload.get("command"), "payload.command 不应为 None")

    @staticmethod
    def test_raise_command_via_payload() -> None:
        """RaiseCommandIntent 直接构造."""
        intent = RaiseCommandIntent(payload={"command": {"type": "x"}})
        expect_not_none(intent.payload.get("command"), "payload.command 不应为 None")


class TestIntentKindLiteralSet:
    """IntentKind 字面量集合完整性."""

    @staticmethod
    def test_intent_kind_include_send_text() -> None:
        """IntentKind 包含 send_text."""
        all_kinds = {*IntentKind.__args__}  # type: ignore[attr-defined]
        assert "send_text" in all_kinds, "send_text 必须在 IntentKind 中"

    @staticmethod
    def test_intent_kind_include_audit_log() -> None:
        """IntentKind 包含 audit_log."""
        all_kinds = {*IntentKind.__args__}  # type: ignore[attr-defined]
        assert "audit_log" in all_kinds, "audit_log 必须在 IntentKind 中"


__all__ = [
    "TestAuditLogIntentContract",
    "TestIntentKindLiteralSet",
    "TestRaiseCommandIntentContract",
    "TestRememberIntentContract",
    "TestSendFileIntentContract",
    "TestSendImageIntentContract",
]
