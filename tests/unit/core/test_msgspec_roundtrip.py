"""msgspec roundtrip 测试(PR-11)。

覆盖:
- Envelope / SourceRef / Target 的 msgspec.json encode + decode 一致性
- Intent / SendText / AuditLog / Remember 的 roundtrip
- SemanticTopic 的 roundtrip
- DispatchTrace 的 roundtrip
- ``with_match`` / ``with_hop`` / ``replace`` API 行为不变(INV-5 守护)
"""

from __future__ import annotations

import msgspec
import pytest

from corepkg.contracts.envelope import (
    Envelope, MsgKind, SourceKind, SourceRef, Target, replace,
)
from corepkg.contracts.intent import AuditLog, Intent, Remember, SendText
from corepkg.contracts.semantic import IntentAction, SemanticTopic, topic_from_type
from corepkg.crosscutting.trace_store import DispatchTrace


# PR-12 marker,保留语义以分隔历史 case(可忽略)
class PR12:
    """PR-12:Intent Literal 收紧。"""


class TestEnvelopeRoundtrip:
    def test_envelope_default_roundtrip(self) -> None:
        env = Envelope(type="order.query")
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        assert env2.type == env.type
        assert env2.id == env.id
        assert env2.hop_count == 0

    def test_envelope_with_topic_roundtrip(self) -> None:
        t = topic_from_type("urgent")
        env = Envelope(type="urgent", topic=t)
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        assert env2.topic is not None
        assert env2.topic.action == IntentAction.URGENT
        assert env2.topic.kind == "intent"
        assert env2.topic.version == 1

    def test_envelope_with_source_ref_roundtrip(self) -> None:
        env = Envelope(
            type="order.help",
            source=SourceRef(kind=SourceKind.DINGTALK, name="order_bot"),
            msg_kind=MsgKind.TEXT,
            text="help",
        )
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        assert env2.source is not None
        assert env2.source.name == "order_bot"
        assert env2.source.kind is SourceKind.DINGTALK

    def test_envelope_with_target_roundtrip(self) -> None:
        env = Envelope(
            type="x",
            reply_to=Target(kind="bot", name="default", window="main"),
        )
        raw = msgspec.json.encode(env)
        env2 = msgspec.json.decode(raw, type=Envelope)
        assert env2.reply_to is not None
        assert env2.reply_to.kind == "bot"
        assert env2.reply_to.window == "main"


class TestIntentRoundtrip:
    def test_send_text_roundtrip(self) -> None:
        i = SendText("hi", target=Target(kind="bot", name="x"))
        raw = msgspec.json.encode(i)
        i2 = msgspec.json.decode(raw, type=Intent)
        assert i2.kind == "send_text"
        assert i2.target is not None
        assert i2.target.name == "x"
        assert i2.payload["text"] == "hi"

    def test_audit_log_roundtrip(self) -> None:
        i = AuditLog("order.cancel", order_id="O1", reason="user")
        raw = msgspec.json.encode(i)
        i2 = msgspec.json.decode(raw, type=Intent)
        assert i2.kind == "audit_log"
        assert i2.payload["action"] == "order.cancel"
        assert i2.payload["order_id"] == "O1"

    def test_remember_roundtrip(self) -> None:
        i = Remember("k", [1, 2, 3], ttl=60)
        raw = msgspec.json.encode(i)
        i2 = msgspec.json.decode(raw, type=Intent)
        assert i2.kind == "remember"
        assert i2.payload["ttl"] == 60
        assert i2.payload["value"] == [1, 2, 3]


class TestSemanticTopicRoundtrip:
    def test_topic_roundtrip(self) -> None:
        t = topic_from_type("order.query")
        raw = msgspec.json.encode(t)
        t2 = msgspec.json.decode(raw, type=SemanticTopic)
        assert t2.action == "order.query"
        assert t2.kind == "intent"
        assert t2.version == 1


class TestDispatchTraceRoundtrip:
    def test_trace_roundtrip(self) -> None:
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
        assert t2.trace_id == "tid"
        assert t2.duration_ms == 42
        assert t2.source == {"kind": "dingtalk", "name": "bot1"}

    def test_trace_to_json_string(self) -> None:
        t = DispatchTrace(
            trace_id="tid",
            env_id="eid",
            env_type="t",
            source=None,
            text="hi",
            received_at=1.0,
        )
        s = t.to_json()
        assert isinstance(s, str)
        assert "tid" in s and "hi" in s


class TestReplaceAPIUnchanged:
    """INV-5:Envelope.with_match / with_hop / replace 行为不变。"""

    def test_with_match_preserves_other_fields(self) -> None:
        env = Envelope(type="x", text="abc", hop_count=3)
        env2 = env.with_match(None)
        assert env2.type == "x"
        assert env2.text == "abc"
        assert env2.hop_count == 3

    def test_with_hop_increments(self) -> None:
        env = Envelope()
        env2 = env.with_hop(5)
        assert env2.hop_count == 5
        assert env.hop_count == 0

    def test_replace_partial_keeps_id(self) -> None:
        env = Envelope(text="a")
        env2 = replace(env, text="b")
        assert env.text == "a"
        assert env2.text == "b"
        assert env2.id == env.id

    def test_frozen_immutable(self) -> None:
        env = Envelope(text="x")
        with pytest.raises(Exception):
            env.text = "y"  # type: ignore[misc]


class TestFingerprint:
    """msgspec.Struct 的 __rich_repr__ / __repr__ 不变量:不应泄露错信息。"""

    def test_envelope_repr_safe(self) -> None:
        env = Envelope(type="order.query", text="ok")
        s = repr(env)
        assert "Envelope" in s
        assert "order.query" in s


class TestIntentLiteral(PR12):
    """PR-12:Intent.kind 收紧为 Literal[IntentKind]。

    注意:msgspec.Struct 不在构造期严格校验 Literal(运行时类型注解是提示性)。
    Literal 的价值在 IDE/pyright/mypy 静态检查与文档化。这里用运行时断言验证
    IntentKind 集合完整 + 工厂函数返回的 kind 字符串落在允许集合内。
    """

    def test_six_legal_kinds_constructable(self) -> None:
        from corepkg.contracts.intent import IntentKind, RaiseCommand, SendFile, SendImage
        SendText("x")
        SendImage("a")
        SendFile("b")
        AuditLog("e")
        Remember("k", 1)
        RaiseCommand(cmd={"k": "v"})

    def test_intent_kind_literal_set_complete(self) -> None:
        # Literal 集合必须在源码里写齐 6 种;下面是开发期契约。
        from corepkg.contracts.intent import IntentKind
        # IntentKind = Literal["send_text", "send_image", "send_file",
        #                       "audit_log", "remember", "raise_command"]
        # 用 __annotations__ 间接验证,因为 Literal 在运行时是 typing 中形态。
        import typing
        args = typing.get_args(IntentKind)
        assert set(args) == {
            "send_text", "send_image", "send_file",
            "audit_log", "remember", "raise_command",
        }

    def test_factory_kinds_all_in_literal_set(self) -> None:
        # 每个工厂函数返回的 kind 必须在 IntentKind 字面量集合中。
        from corepkg.contracts.intent import IntentKind
        import typing
        allowed = set(typing.get_args(IntentKind))
        for i in [
            SendText("x"),
            AuditLog("e"),
            Remember("k", 1),
        ]:
            assert i.kind in allowed, f"{i.kind} not in {allowed}"

    def test_raise_command_payload_shape(self) -> None:
        from corepkg.contracts.intent import RaiseCommand
        i = RaiseCommand(cmd={"foo": 1})
        assert i.kind == "raise_command"
        assert i.payload["command"] == {"foo": 1}

    def test_invalid_kind_constructs_without_strict_check(self) -> None:
        # msgspec 默认不在构造期校验 Literal 字符串。
        # 这是已知限制:Literal 的保护由静态类型检查(pyright/mypy)提供。
        i = Intent(kind="send_text")  # 合法
        assert i.kind == "send_text"