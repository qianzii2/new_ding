# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 契约测试: 字段不变性、序列化、边界值、错误路径.

测试场景:
- 正常: 创建 Envelope、字段默认值、with_* 不可变方法
- 边界: 空字段、超长字段、None source
- 错误: hop_count 超限检测
- 状态: Envelope 不可变性 (frozen)
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import (
    Envelope,
    MsgKind,
    SemanticMeta,
    SourceKind,
    SourceRef,
    Target,
)
from tests.conftest import (
    assert_envelope_id_nonempty,
    assert_envelope_msg_kind,
    assert_envelope_no_source,
    assert_envelope_source,
    assert_envelope_text,
    assert_envelope_type,
    assert_field,
    assert_field_falsy,
    assert_field_not,
    assert_field_truthy,
    assert_has_field,
    assert_not_has_field,
)


class TestEnvelopeCreation:
    """Envelope 创建: 默认值、字段设置、不可变性."""

    @staticmethod
    def test_default_envelope_has_empty_fields() -> None:
        """默认 Envelope 各字段应为空/假值."""
        env = Envelope()
        assert_envelope_id_nonempty(env)
        assert_envelope_type(env, "")
        assert_envelope_no_source(env)
        assert_envelope_msg_kind(env, "unknown")
        assert_envelope_text(env, "")
        assert_field(env, "hop_count", 0)

    @staticmethod
    def test_default_envelope_msg_kind_is_unknown() -> None:
        """默认 Envelope.msg_kind 必须是 UNKNOWN, 不是空字符串."""
        env = Envelope()
        assert_envelope_msg_kind(env, "unknown")
        # 反向断言: 不是 text
        assert_field_not(env, "msg_kind", "text", msg="默认 msg_kind 不应是 text")

    @staticmethod
    def test_envelope_with_source() -> None:
        """Envelope 可以设置 source 字段."""
        env = Envelope(
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        assert_envelope_source(env, "dingtalk", "bot1")

    @staticmethod
    def test_envelope_cannot_mutate_fields() -> None:
        """Envelope 是 frozen, 不能直接修改字段."""
        env = Envelope(text="hello")
        with pytest.raises(AttributeError, match="immutable"):
            env.text = "world"  # type: ignore[misc]

    @staticmethod
    def test_envelope_with_match_creates_new_instance() -> None:
        """with_match() 返回新实例, 不修改原实例."""
        env = Envelope()
        new_env = env.with_match("fake_match")
        # 新实例有 match 字段
        assert_field(new_env, "match", "fake_match")
        # 原实例不变
        assert_field_falsy(env, "match")

    @staticmethod
    def test_envelope_with_hop_increments() -> None:
        """with_hop() 设置 hop_count."""
        env = Envelope()
        hopped = env.with_hop(3)
        assert_field(env, "hop_count", 0, msg="原实例 hop_count 不变")
        assert_field(hopped, "hop_count", 3, msg="新实例 hop_count 已设置")

    @staticmethod
    def test_envelope_with_meta() -> None:
        """with_meta() 设置 meta 字段."""
        from corepkg.contracts.semantic import SemanticTopic
        meta = SemanticMeta(
            topic=SemanticTopic(kind="intent", version=1, action="order.query"),
        )
        env = Envelope()
        updated = env.with_meta(meta)
        assert updated.meta is not None
        assert updated.topic is not None
        assert_field(updated.topic, "action", "order.query")
        # 原实例 meta 不变
        assert env.meta is None

    @staticmethod
    def test_envelope_topic_property_returns_none_when_no_meta() -> None:
        """无 meta 时, topic property 返回 None."""
        env = Envelope()
        assert env.topic is None

    @staticmethod
    def test_envelope_topic_property_returns_from_meta() -> None:
        """有 meta 时, topic property 返回 meta.topic."""
        from corepkg.contracts.semantic import SemanticTopic
        topic = SemanticTopic(kind="intent", version=1, action="order.query")
        env = Envelope(meta=SemanticMeta(topic=topic))
        assert env.topic is not None
        assert_field(env.topic, "action", "order.query")


class TestEnvelopeBoundary:
    """Envelope 边界值测试."""

    @staticmethod
    def test_empty_text_is_empty_string() -> None:
        """空文本应保持空字符串, 不是 None."""
        env = Envelope(text="")
        assert_envelope_text(env, "")
        assert env.text is not None, "text 应该是 '' 而不是 None"

    @staticmethod
    def test_very_long_text() -> None:
        """超长文本 Envelope 可以正常创建."""
        long_text = "x" * 10000
        env = Envelope(text=long_text)
        assert len(env.text) == 10000

    @staticmethod
    def test_envelope_with_none_source_msg_id() -> None:
        """source_msg_id 为 None 时不应崩溃."""
        env = Envelope(source_msg_id=None)
        assert env.source_msg_id is None

    @staticmethod
    def test_envelope_with_zero_hop_count() -> None:
        """hop_count 为 0 是合法值."""
        env = Envelope(hop_count=0)
        assert_field(env, "hop_count", 0)

    @staticmethod
    def test_envelope_source_ref_is_none_by_default() -> None:
        """未设置 source 时, source 为 None."""
        env = Envelope()
        assert_envelope_no_source(env)

    @staticmethod
    def test_envelope_received_at_is_set() -> None:
        """received_at 在创建时自动设置为当前时间戳 (浮点数)."""
        env = Envelope()
        assert isinstance(env.received_at, float)
        assert env.received_at > 0, "received_at 应为正浮点数"


class TestEnvelopeSourceRef:
    """SourceRef 边界测试."""

    @staticmethod
    def test_source_ref_kind_enum() -> None:
        """SourceRef.kind 是 SourceKind 枚举."""
        ref = SourceRef(kind=SourceKind.ERP, name="erp1")
        assert_field(ref, "kind", "erp")

    @staticmethod
    def test_source_ref_name_required() -> None:
        """SourceRef.name 是必填字段."""
        ref = SourceRef(kind=SourceKind.INTERNAL, name="scheduler")
        assert_field(ref, "name", "scheduler")

    @staticmethod
    def test_source_ref_not_equals_different_name() -> None:
        """不同 name 的 SourceRef 不相等."""
        a = SourceRef(kind=SourceKind.DINGTALK, name="bot1")
        b = SourceRef(kind=SourceKind.DINGTALK, name="bot2")
        assert a != b, "不同 name 的 SourceRef 应不相等"

    @staticmethod
    def test_source_ref_equals_same() -> None:
        """相同字段的 SourceRef 相等."""
        a = SourceRef(kind=SourceKind.DINGTALK, name="bot1")
        b = SourceRef(kind=SourceKind.DINGTALK, name="bot1")
        assert a == b, "相同字段的 SourceRef 应相等"


class TestEnvelopeTarget:
    """Target 测试."""

    @staticmethod
    def test_target_bot_kind() -> None:
        """Bot Target 的 kind 为 'bot'."""
        t = Target(kind="bot", name="bot1")
        assert_field(t, "kind", "bot")
        assert_field(t, "name", "bot1")

    @staticmethod
    def test_target_erp_kind() -> None:
        """ERP Target 的 kind 为 'erp'."""
        t = Target(kind="erp", name="erp1")
        assert_field(t, "kind", "erp")
        assert_field(t, "name", "erp1")

    @staticmethod
    def test_target_window_none_by_default() -> None:
        """Target.window 默认为 None."""
        t = Target(kind="bot", name="bot1")
        assert t.window is None

    @staticmethod
    def test_target_message_type_default() -> None:
        """Target.message_type 默认为 'erp.reply'."""
        t = Target(kind="erp", name="erp1")
        assert_field(t, "message_type", "erp.reply")


class TestEnvelopeMsgKind:
    """MsgKind 枚举测试."""

    @staticmethod
    def test_msg_kind_text() -> None:
        assert MsgKind.TEXT == "text"

    @staticmethod
    def test_msg_kind_image() -> None:
        assert MsgKind.IMAGE == "image"

    @staticmethod
    def test_msg_kind_unknown() -> None:
        assert MsgKind.UNKNOWN == "unknown"

    @staticmethod
    def test_msg_kind_from_string() -> None:
        """MsgKind 可以从字符串构造."""
        assert MsgKind("text") == MsgKind.TEXT
        assert MsgKind("image") == MsgKind.IMAGE

    @staticmethod
    def test_msg_kind_invalid_raises() -> None:
        """无效的 MsgKind 字符串应抛出 ValueError."""
        with pytest.raises(ValueError):
            MsgKind("nonexistent")


class TestEnvelopeSerialization:
    """Envelope 序列化兼容性."""

    @staticmethod
    def test_envelope_to_json() -> None:
        """Envelope 可以序列化为 JSON."""
        import msgspec
        env = Envelope(
            id="test-001",
            type="dingtalk.message",
            text="hello",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        data = msgspec.json.encode(env)
        assert len(data) > 0

    @staticmethod
    def test_envelope_roundtrip() -> None:
        """Envelope JSON 序列化往返: 关键字段保持不变."""
        import msgspec
        original = Envelope(
            id="test-001",
            type="dingtalk.message",
            text="hello world",
            msg_kind=MsgKind.TEXT,
            hop_count=1,
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        encoded = msgspec.json.encode(original)
        decoded = msgspec.json.decode(encoded, type=Envelope)
        # 精确断言关键字段
        assert_field(decoded, "id", original.id)
        assert_field(decoded, "type", original.type)
        assert_field(decoded, "text", original.text)
        assert_field(decoded, "msg_kind", original.msg_kind)
        assert_field(decoded, "hop_count", original.hop_count)
        # 反向断言: match 不应被序列化 (re.Match 不可序列化)
        assert decoded.match is None

    @staticmethod
    def test_envelope_roundtrip_with_meta() -> None:
        """带 meta 的 Envelope 序列化往返."""
        import msgspec
        from corepkg.contracts.semantic import SemanticTopic
        original = Envelope(
            id="test-meta",
            type="order.query",
            text="查询订单",
            meta=SemanticMeta(
                topic=SemanticTopic(kind="intent", version=1, action="order.query"),
            ),
        )
        encoded = msgspec.json.encode(original)
        decoded = msgspec.json.decode(encoded, type=Envelope)
        assert decoded.meta is not None
        assert decoded.meta.topic is not None
        assert_field(decoded.meta.topic, "action", "order.query")


class TestEnvelopeDarkScenarios:
    """Envelope 暗场景: 错误路径与异常传播."""

    @staticmethod
    def test_hop_count_exceeds_limit_detection() -> None:
        """hop_count 超过限制时应被检测到 (调度层负责, envelope 本身不限制)."""
        env = Envelope(hop_count=100)
        # Envelope 本身不拒绝大 hop_count, 调度层负责限制
        assert_field(env, "hop_count", 100)

    @staticmethod
    def test_envelope_with_none_content() -> None:
        """content 为 None 时, 应能正常创建 (msgspec 默认 factory 会处理)."""
        env = Envelope()
        assert isinstance(env.content, dict)
        assert len(env.content) == 0

    @staticmethod
    def test_envelope_with_none_raw() -> None:
        """raw 为 None 时, 应能正常创建."""
        env = Envelope()
        assert isinstance(env.raw, dict)
        assert len(env.raw) == 0

    @staticmethod
    def test_envelope_source_is_none_for_internal() -> None:
        """内部消息的 source 可以为 None."""
        env = Envelope(type="internal.command", source=None)
        assert_envelope_no_source(env)

    @staticmethod
    def test_source_ref_immutable() -> None:
        """SourceRef 也是 frozen."""
        ref = SourceRef(kind=SourceKind.DINGTALK, name="bot1")
        with pytest.raises(AttributeError, match="immutable"):
            ref.name = "bot2"  # type: ignore[misc]