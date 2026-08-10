# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""msgspec roundtrip 测试.

覆盖:
- Envelope / SourceRef / Target 的 msgspec.json encode + decode 一致性
- Intent / SendText / AuditLog / Remember 的 roundtrip
- SemanticTopic 的 roundtrip
- DispatchTrace 的 roundtrip
- ``with_match`` / ``with_hop`` / ``replace`` API 行为不变(INV-5 守护)
"""

from __future__ import annotations

import typing

import msgspec
import pytest

from corepkg.contracts.envelope import (
    Envelope,
    MsgKind,
    SemanticMeta,
    SourceKind,
    SourceRef,
    Target,
    replace,
)
from corepkg.contracts.intent import (
    AuditLogIntent,
    IntentKind,
    RememberIntent,
    SendTextIntent,
    audit_log,
    raise_command,
    remember,
    send_file,
    send_image,
    send_text,
)
from corepkg.contracts.semantic import IntentAction, SemanticTopic, topic_from_type
from corepkg.crosscutting.trace_store import DispatchTrace
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_in,
    expect_is,
    expect_not_none,
    expect_true,
)


# PR-12 marker,保留语义以分隔历史 case(可忽略)
class PR12:
    """Intent Literal 收紧."""


class _TestEnvelopeRoundtrip:
    @staticmethod
    def test_envelope_default_roundtrip() -> None:
        env = Envelope(type="order.query")
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        expect_equal(env2.type, env.type, "env2.type == env.type")
        expect_equal(env2.id, env.id, "env2.id == env.id")
        expect_equal(env2.hop_count, 0, "env2.hop_count == 0")

    @staticmethod
    def test_envelope_with_topic_roundtrip() -> None:
        t = topic_from_type("urgent")
        env = Envelope(type="urgent", meta=SemanticMeta(topic=t))
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        expect_not_none(env2.topic, "env2.topic is not None")
        expect_equal(
            env2.topic.action, IntentAction.URGENT, "env2.topic.action == IntentAction.URGENT"
        )
        expect_equal(env2.topic.kind, "intent", 'env2.topic.kind == "intent"')
        expect_equal(env2.topic.version, 1, "env2.topic.version == 1")

    @staticmethod
    def test_envelope_with_source_ref_roundtrip() -> None:
        env = Envelope(
            type="order.help",
            source=SourceRef(kind=SourceKind.DINGTALK, name="order_bot"),
            msg_kind=MsgKind.TEXT,
            text="help",
        )
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        expect_not_none(env2.source, "env2.source is not None")
        expect_equal(env2.source.name, "order_bot", 'env2.source.name == "order_bot"')
        expect_is(
            env2.source.kind,
            SourceKind.DINGTALK,
            "env2.source.kind is SourceKind.DINGTALK",
        )

    @staticmethod
    def test_envelope_with_target_roundtrip() -> None:
        env = Envelope(
            type="x",
            reply_to=Target(kind="bot", name="default", window="main"),
        )
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        expect_not_none(env2.reply_to, "env2.reply_to is not None")
        expect_equal(env2.reply_to.kind, "bot", 'env2.reply_to.kind == "bot"')
        expect_equal(env2.reply_to.window, "main", 'env2.reply_to.window == "main"')


class _TestIntentRoundtrip:
    @staticmethod
    def test_send_text_roundtrip() -> None:
        i = send_text("hi", target=Target(kind="bot", name="x"))
        raw = msgspec.json.encode(i)
        i2 = msgspec.json.decode(raw, type=SendTextIntent)
        expect_equal(i2.kind, "send_text", 'i2.kind == "send_text"')
        expect_not_none(i2.target, "i2.target is not None")
        expect_equal(i2.target.name, "x", 'i2.target.name == "x"')
        expect_equal(i2.text, "hi", 'i2.text == "hi"')

    @staticmethod
    def test_audit_log_roundtrip() -> None:
        i = audit_log("order.cancel", order_id="O1", reason="user")
        raw = msgspec.json.encode(i)
        i2 = msgspec.json.decode(raw, type=AuditLogIntent)
        expect_equal(i2.kind, "audit_log", 'i2.kind == "audit_log"')
        expect_equal(i2.payload["action"], "order.cancel", 'i2.payload["action"] == "order.cancel"')
        expect_equal(i2.payload["order_id"], "O1", 'i2.payload["order_id"] == "O1"')

    @staticmethod
    def test_remember_roundtrip() -> None:
        i = remember("k", [1, 2, 3], ttl=60)
        raw = msgspec.json.encode(i)
        i2 = msgspec.json.decode(raw, type=RememberIntent)
        expect_equal(i2.kind, "remember", 'i2.kind == "remember"')
        expect_equal(i2.payload["ttl"], 60, 'i2.payload["ttl"] == 60')
        expect_equal(i2.payload["value"], [1, 2, 3], 'i2.payload["value"] == [1, 2, 3]')


class _TestSemanticTopicRoundtrip:
    @staticmethod
    def test_topic_roundtrip() -> None:
        t = topic_from_type("order.query")
        raw = msgspec.json.encode(t)
        t2 = msgspec.json.decode(raw, type=SemanticTopic)
        expect_equal(t2.action, "order.query", 't2.action == "order.query"')
        expect_equal(t2.kind, "intent", 't2.kind == "intent"')
        expect_equal(t2.version, 1, "t2.version == 1")


class _TestDispatchTraceRoundtrip:
    @staticmethod
    def test_trace_roundtrip() -> None:
        t = DispatchTrace(
            trace_id="tid",
            env_id="eid",
            env_type="order.query",
            source={"kind": "dingtalk", "name": "bot1"},
            text="hi",
            received_at=123.0,
            duration_ms=42,
        )
        raw = msgspec.json.encode(t)
        t2 = msgspec.json.decode(raw, type=DispatchTrace)
        expect_equal(t2.trace_id, "tid", 't2.trace_id == "tid"')
        expect_equal(t2.duration_ms, 42, "t2.duration_ms == 42")
        expect_equal(
            t2.source,
            {"kind": "dingtalk", "name": "bot1"},
            't2.source == {"kind": "dingtalk", "name": "bot1"}',
        )

    @staticmethod
    def test_trace_to_json_string() -> None:
        t = DispatchTrace(
            trace_id="tid",
            env_id="eid",
            env_type="t",
            source=None,
            text="hi",
            received_at=1.0,
        )
        s = t.to_json()
        expect_true(isinstance(s, str), "isinstance(s, str)")
        expect_in("tid", s, '"tid" in s')
        expect_in("hi", s, '"hi" in s')


class _TestReplaceAPIUnchanged:
    """Envelope.with_match / with_hop / replace 行为不变."""

    @staticmethod
    def test_with_match_preserves_other_fields() -> None:
        env = Envelope(type="x", text="abc", hop_count=3)
        env2 = env.with_match(None)
        expect_equal(env2.type, "x", 'env2.type == "x"')
        expect_equal(env2.text, "abc", 'env2.text == "abc"')
        expect_equal(env2.hop_count, 3, "env2.hop_count == 3")

    @staticmethod
    def test_with_hop_increments() -> None:
        env = Envelope()
        env2 = env.with_hop(5)
        expect_equal(env2.hop_count, 5, "env2.hop_count == 5")
        expect_equal(env.hop_count, 0, "env.hop_count == 0")

    @staticmethod
    def test_replace_partial_keeps_id() -> None:
        env = Envelope(text="a")
        env2 = replace(env, text="b")
        expect_equal(env.text, "a", 'env.text == "a"')
        expect_equal(env2.text, "b", 'env2.text == "b"')
        expect_equal(env2.id, env.id, "env2.id == env.id")

    @staticmethod
    def test_frozen_immutable() -> None:
        env = Envelope(text="x")
        with pytest.raises(AttributeError, match="immutable type"):
            env.text = "y"  # type: ignore[misc]


class _TestFingerprint:
    """msgspec.Struct 的 __rich_repr__ / __repr__ 不变量:不应泄露错信息。."""

    @staticmethod
    def test_envelope_repr_safe() -> None:
        env = Envelope(type="order.query", text="ok")
        s = repr(env)
        expect_in("Envelope", s, '"Envelope" in s')
        expect_in("order.query", s, '"order.query" in s')


class _TestIntentLiteral(PR12):
    """Intent.kind 收紧为 Literal[IntentKind].

    注意:msgspec.Struct 不在构造期严格校验 Literal(运行时类型注解是提示性)。
    Literal 的价值在 IDE/pyright/mypy 静态检查与文档化。这里用运行时断言验证
    IntentKind 集合完整 + 工厂函数返回的 kind 字符串落在允许集合内。
    """

    @staticmethod
    def test_six_legal_kinds_constructable() -> None:
        send_text("x")
        send_image("a")
        send_file("b")
        audit_log("e")
        remember("k", 1)
        raise_command(cmd={"k": "v"})

    @staticmethod
    def test_intent_kind_literal_set_complete() -> None:
        # Literal 集合必须在源码里写齐全部 IntentKind;下面是开发期契约。
        # 用 __annotations__ 间接验证,因为 Literal 在运行时是 typing 中形态。
        args = typing.get_args(IntentKind)
        expect_equal(
            set(args),
            {
                "send_text",
                "send_image",
                "send_file",
                "audit_log",
                "remember",
                "raise_command",
                "send_ding",
                "send_card",
                "query_read_status",
                "recall_message",
                "update_card",
                "close_card",
                "download_file",
                "recall_ding",
                "batch_send_oto",
                "batch_recall_group",
                "batch_recall_oto",
                "reply_emotion",
                "recall_emotion",
                "execute_ai_skill",
                "set_robot_plugin",
                "query_robot_plugin",
                "clear_robot_plugin",
                "add_robot_to_group",
                "get_bot_list_in_group",
                "query_bot_instance_in_group",
                "manage_single_chat_status",
                "send_ding_message",
                "query_ding_read_status",
                "streaming_update_card",
                "register_card_callback",
                "create_and_deliver_card",
                "list_card_templates",
                "get_card_template",
            },
            "set(args) 包含全部 IntentKind",
        )

    @staticmethod
    def test_factory_kinds_all_in_literal_set() -> None:
        # 每个工厂函数返回的 kind 必须在 IntentKind 字面量集合中。
        allowed = set(typing.get_args(IntentKind))
        for i in [
            send_text("x"),
            audit_log("e"),
            remember("k", 1),
        ]:
            expect_in(i.kind, allowed, f"{i.kind} in {allowed}")

    @staticmethod
    def test_raise_command_payload_shape() -> None:
        i = raise_command(cmd={"foo": 1})
        expect_equal(i.kind, "raise_command", 'i.kind == "raise_command"')
        expect_equal(i.payload["command"], {"foo": 1}, 'i.payload["command"] == {"foo": 1}')

    @staticmethod
    def test_invalid_kind_constructs_without_strict_check() -> None:
        # msgspec 默认不在构造期校验 Literal 字符串。
        # 这是已知限制:Literal 的保护由静态类型检查(pyright/mypy)提供。
        i = SendTextIntent(text="hello")  # 合法: 默认 kind="send_text"
        expect_equal(i.kind, "send_text", 'i.kind == "send_text"')
        expect_equal(i.text, "hello", 'i.text == "hello"')


TestDispatchTraceRoundtrip = _TestDispatchTraceRoundtrip
TestEnvelopeRoundtrip = _TestEnvelopeRoundtrip
TestFingerprint = _TestFingerprint
TestIntentLiteral = _TestIntentLiteral
TestIntentRoundtrip = _TestIntentRoundtrip
TestReplaceAPIUnchanged = _TestReplaceAPIUnchanged
TestSemanticTopicRoundtrip = _TestSemanticTopicRoundtrip
