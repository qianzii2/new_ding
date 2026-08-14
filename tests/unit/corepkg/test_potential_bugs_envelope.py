# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 基础契约 + TopicRegistry 单例污染测试.

观察到的潜在 bug:

1. ``Envelope.id`` 由 ``uuid4().hex[:12]`` 生成 — 12 位 hex = 48 bit, 生日
   碰撞概率在 2^24 (16M) 消息时已可见. **大量并发消息场景下应警惕**.

2. ``Envelope.with_match`` / ``with_hop`` — 期望仅替换对应字段, 其它字段不
   变. 现有测试只覆盖了替换后值正确, 未覆盖"其它字段不变".

3. ``TopicRegistry.instance()`` 是进程级单例, ``reset()`` 只在测试 fixture
   末尾调用. 多 App 实例跑同一进程会互相污染 (生产隐患).

Tests:
- :class:`TestEnvelopeIdUniqueness` — id 生成的独立性 + 长度
- :class:`TestEnvelopeImmutability` — frozen 不变量 + with_* 不动其它字段
- :class:`TestEnvelopeDefaultValues` — 默认字段值正确
- :class:`TestTopicRegistrySingletonLifecycle` — reset 后旧 instance 失活
"""

from __future__ import annotations

from corepkg.contracts.envelope import (
    Envelope,
    MsgKind,
    SourceKind,
    SourceRef,
)
from corepkg.contracts.semantic import IntentAction, SemanticTopic, TopicRegistry, topic_from_type
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is_not,
    expect_none,
    expect_true,
)


# ---------------------------------------------------------------------------
# Envelope.id 唯一性
# ---------------------------------------------------------------------------


class TestEnvelopeIdUniqueness:
    """Envelope.id 是 12 位 hex, 抽样不应重复."""

    @staticmethod
    def test_id_length_is_12() -> None:
        env = Envelope()
        expect_equal(len(env.id), 12, f"id 长度应 = 12, 实际 {len(env.id)}")

    @staticmethod
    def test_id_default_factory_uses_uuid4() -> None:
        """两个空 Envelope 的 id 应不同 (uuid4 来源)."""
        e1 = Envelope()
        e2 = Envelope()
        expect_is_not(
            e1.id,
            e2.id,
            f"两个空 Envelope 的 id 应不同: {e1.id!r} vs {e2.id!r}",
        )

    @staticmethod
    def test_id_hex_charset() -> None:
        """id 仅由 0-9a-f 组成."""
        import re

        for _ in range(50):
            env = Envelope()
            expect_true(
                bool(re.fullmatch(r"[0-9a-f]{12}", env.id)),
                f"id={env.id!r} 不符合 12 位 hex 格式",
            )

    @staticmethod
    def test_id_collision_in_10k_samples() -> None:
        """10K 个 Envelope.id 不应有碰撞 (uuid4 12 hex 的生日概率 ≈ 2.7e-9)."""
        seen: set[str] = set()
        for _ in range(10_000):
            env = Envelope()
            if env.id in seen:
                # 命中 -> 暴露问题
                msg = f"id={env.id} 重复 (10K 抽样应无碰撞)"
                raise AssertionError(msg)
            seen.add(env.id)


# ---------------------------------------------------------------------------
# Envelope 不可变 + with_match/with_hop
# ---------------------------------------------------------------------------


class TestEnvelopeImmutability:
    """Envelope frozen=True, 不可 mutate, with_* 走 replace 不破坏其它字段."""

    @staticmethod
    def test_with_match_preserves_other_fields() -> None:
        env = Envelope(
            type="x",
            text="hello",
            msg_kind=MsgKind.TEXT,
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            trace_id="t-1",
        )
        # 假装一个 match 对象 (用 mock)
        sentinel = object()
        new_env = env.with_match(sentinel)
        expect_equal(new_env.type, "x", "type 应保持")
        expect_equal(new_env.text, "hello", "text 应保持")
        expect_equal(new_env.msg_kind, MsgKind.TEXT, "msg_kind 应保持")
        expect_equal(new_env.trace_id, "t-1", "trace_id 应保持")
        # match 字段应被替换
        expect_is_not(
            new_env.match,
            env.match,
            "with_match 后 match 字段应改变",
        )

    @staticmethod
    def test_with_hop_preserves_other_fields() -> None:
        env = Envelope(
            type="x",
            text="hello",
            msg_kind=MsgKind.TEXT,
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            trace_id="t-1",
            hop_count=0,
        )
        new_env = env.with_hop(5)
        expect_equal(new_env.hop_count, 5, "hop_count 应 = 5")
        expect_equal(new_env.type, "x", "type 应保持")
        expect_equal(new_env.text, "hello", "text 应保持")
        expect_equal(new_env.trace_id, "t-1", "trace_id 应保持")

    @staticmethod
    def test_envelope_frozen_blocks_direct_assignment() -> None:
        """frozen=True 时直接赋值应抛 AttributeError."""
        env = Envelope()
        # 用 expect_raises 的等价写法 (避免 import 循环)
        raised = False
        try:
            env.text = "mutated"  # type: ignore[misc]
        except AttributeError:
            raised = True
        expect_true(raised, "frozen Envelope 不应允许直接赋值")


# ---------------------------------------------------------------------------
# Envelope 默认值
# ---------------------------------------------------------------------------


class TestEnvelopeDefaultValues:
    """Envelope 默认字段值应符合预期."""

    @staticmethod
    def test_default_msg_kind_is_unknown() -> None:
        env = Envelope()
        expect_equal(env.msg_kind, MsgKind.UNKNOWN, "默认 msg_kind 应 = UNKNOWN")

    @staticmethod
    def test_default_source_is_none() -> None:
        env = Envelope()
        expect_none(env.source, "默认 source 应 = None")

    @staticmethod
    def test_default_text_is_empty() -> None:
        env = Envelope()
        expect_equal(env.text, "", "默认 text 应 = ''")

    @staticmethod
    def test_default_hop_count_zero() -> None:
        env = Envelope()
        expect_equal(env.hop_count, 0, "默认 hop_count 应 = 0")

    @staticmethod
    def test_default_trace_id_empty() -> None:
        env = Envelope()
        expect_equal(env.trace_id, "", "默认 trace_id 应 = ''")

    @staticmethod
    def test_default_topic_none() -> None:
        env = Envelope()
        expect_none(env.topic, "默认 topic 应 = None")


# ---------------------------------------------------------------------------
# TopicRegistry 单例
# ---------------------------------------------------------------------------


class TestTopicRegistrySingletonLifecycle:
    """TopicRegistry 是单例, reset 后旧 instance 应不再被 instance() 持有."""

    @staticmethod
    def test_reset_clears_instance() -> None:
        TopicRegistry.reset()
        reg1 = TopicRegistry.instance()
        TopicRegistry.reset()
        reg2 = TopicRegistry.instance()
        # 新 instance 应不同于旧 instance
        expect_is_not(reg1, reg2, "reset 后 instance() 应返回新对象")

    @staticmethod
    def test_subscribers_after_reset_is_empty() -> None:
        TopicRegistry.reset()
        reg = TopicRegistry.instance()
        topic = SemanticTopic(kind="intent", version=1, action="order.query")

        def h(_e: object) -> None:
            pass

        reg.subscribe(topic, h)
        expect_equal(len(reg.subscribers(topic)), 1, "subscribe 后应 = 1")
        TopicRegistry.reset()
        reg2 = TopicRegistry.instance()
        # 新 reg2 上同 topic 应当 0 订阅 (旧 reg1 已 GC, 但 instance() 已切)
        expect_equal(
            len(reg2.subscribers(topic)),
            0,
            "reset 后新 instance 上订阅应 = 0",
        )


# ---------------------------------------------------------------------------
# topic_from_type
# ---------------------------------------------------------------------------


class TestTopicFromType:
    """v4 type 字符串 -> SemanticTopic 映射契约."""

    @staticmethod
    def test_known_type_maps_to_known_action() -> None:
        t = topic_from_type("order.query")
        expect_equal(t.kind, "intent", "kind 应 = 'intent'")
        expect_equal(t.action, "order.query", "action 应 = order.query")
        expect_equal(t.version, 1, "version 应 = 1")

    @staticmethod
    def test_unknown_type_keeps_identity() -> None:
        # 恒等映射: 未知 type 保留原始字符串
        t = topic_from_type("nonexistent.foo.bar")
        expect_equal(t.action, "nonexistent.foo.bar", "未知 type 应保留原始字符串")

    @staticmethod
    def test_empty_string_maps_to_unknown() -> None:
        t = topic_from_type("")
        expect_equal(t.action, IntentAction.UNKNOWN, "空字符串应 -> UNKNOWN")


__all__ = [
    "TestEnvelopeDefaultValues",
    "TestEnvelopeIdUniqueness",
    "TestEnvelopeImmutability",
    "TestTopicFromType",
    "TestTopicRegistrySingletonLifecycle",
]
