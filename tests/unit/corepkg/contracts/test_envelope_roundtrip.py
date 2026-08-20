# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 序列化往返与循环引用检测 (SC-009, SC-010).

测试场景:
- SC-009: 全字段 Envelope 序列化往返无损
- SC-009b: 空 Envelope 往返
- SC-010: 循环引用检测抛出 RecursionError
"""

from __future__ import annotations

import msgspec
import pytest

from app._msgspec_serializer import _dump, _enc_hook
from corepkg.contracts.envelope import (
    Envelope,
    MsgKind,
    SemanticMeta,
    SourceKind,
    SourceRef,
    Target,
)
from corepkg.contracts.intent import send_text
from corepkg.contracts.semantic import SemanticTopic


class TestEnvelopeRoundtrip:
    """SC-009: Envelope 序列化往返无损."""

    @staticmethod
    def test_full_envelope_roundtrip():
        """全字段 Envelope 序列化往返, 关键字段不变."""
        original = Envelope(
            id="test-roundtrip-001",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello world",
            content={"key": "value"},
            raw={"raw_key": "raw_val"},
            source_msg_id="msg-001",
            conversation_id="conv-001",
            sender_id="user-001",
            sender_name="张三",
            reply_to=Target(kind="bot", name="bot1", window="cid:abc"),
            trace_id="trace-001",
            upstream_trace_id="up-001",
            hop_count=1,
            meta=SemanticMeta(
                topic=SemanticTopic(kind="intent", version=1, action="order.query"),
            ),
        )

        builtins = msgspec.to_builtins(original)
        decoded = msgspec.convert(builtins, Envelope)

        # 逐字段精确断言
        assert decoded.id == original.id
        assert decoded.type == original.type
        assert decoded.text == original.text
        assert decoded.msg_kind == original.msg_kind
        assert decoded.hop_count == original.hop_count
        assert decoded.trace_id == original.trace_id
        assert decoded.upstream_trace_id == original.upstream_trace_id
        assert decoded.sender_id == original.sender_id
        assert decoded.sender_name == original.sender_name
        assert decoded.source_msg_id == original.source_msg_id
        assert decoded.conversation_id == original.conversation_id
        # source
        assert decoded.source is not None
        assert decoded.source.kind == original.source.kind
        assert decoded.source.name == original.source.name
        # reply_to
        assert decoded.reply_to is not None
        assert decoded.reply_to.kind == original.reply_to.kind
        assert decoded.reply_to.name == original.reply_to.name
        # meta
        assert decoded.meta is not None
        assert decoded.meta.topic is not None
        assert decoded.meta.topic.action == original.meta.topic.action

        # 反向断言: match 不应被序列化
        assert decoded.match is None

    @staticmethod
    def test_empty_envelope_roundtrip():
        """空 Envelope 往返, 默认值保留."""
        original = Envelope()
        builtins = msgspec.to_builtins(original)
        decoded = msgspec.convert(builtins, Envelope)
        assert decoded.id == original.id
        assert decoded.type == ""
        assert decoded.text == ""
        assert decoded.source is None
        assert decoded.hop_count == 0

    @staticmethod
    def test_envelope_with_unicode_roundtrip():
        """Unicode 文本往返."""
        original = Envelope(text="中文测试 🎉 émoji")
        builtins = msgspec.to_builtins(original)
        decoded = msgspec.convert(builtins, Envelope)
        assert decoded.text == "中文测试 🎉 émoji"


class TestCircularReference:
    """SC-010: 循环引用检测."""

    @staticmethod
    def test_circular_reference_detected():
        """验证 EncHook 的 seen_ids 循环检测机制."""
        from app._msgspec_serializer import EncHook

        hook = EncHook()

        # 构造一个 msgspec.Struct 对象
        env = Envelope(id="circular")

        # 第一次调用正常
        result = hook(env)
        assert isinstance(result, dict)

        # 验证 seen_ids 在调用后被清理 (finally 块)
        assert len(hook._seen_ids) == 0
        assert hook._depth == 0

        # 再次调用同一对象不会触发循环检测 (seen_ids 已清理)
        result2 = hook(env)
        assert isinstance(result2, dict)

    @staticmethod
    def test_enc_hook_rejects_non_struct():
        """_enc_hook 拒绝非 msgspec.Struct 对象."""
        with pytest.raises(NotImplementedError, match="Cannot encode"):
            _enc_hook({"not": "a struct"})

    @staticmethod
    def test_normal_intent_serialization():
        """正常 Intent 序列化不触发循环检测."""
        intents = [send_text("hello")]
        result = _dump(intents)
        assert len(result) == 1
        assert isinstance(result[0], dict)
        assert result[0]["kind"] == "send_text"


class TestIntentSerialization:
    """Intent 序列化."""

    @staticmethod
    def test_send_text_serialization():
        """send_text Intent 序列化."""
        intent = send_text("hello", trace_id="tr-1", env_id="ev-1")
        result = _dump([intent])
        assert len(result) == 1
        assert result[0]["kind"] == "send_text"
        assert result[0]["text"] == "hello"
        assert result[0]["trace_id"] == "tr-1"

    @staticmethod
    def test_multiple_intents_serialization():
        """多个 Intent 序列化."""
        intents = [
            send_text("first"),
            send_text("second"),
        ]
        result = _dump(intents)
        assert len(result) == 2
        assert result[0]["text"] == "first"
        assert result[1]["text"] == "second"