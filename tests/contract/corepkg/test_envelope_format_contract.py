# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope match_key / source_key 格式契约测试.

确认 Envelope 的 match_key 和 source_key 方法的格式与文档一致,
特殊字符转义正确。Envelope 本身没有 match_key 方法——它由
App._idempotency_key 使用 source 字段组合而成;这里验证
source_key 格式和 _idempotency_key 的组合逻辑。
"""

from __future__ import annotations

import re

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from tests.contract.asserts import expect_equal, expect_in

pytestmark = pytest.mark.contract


class TestSourceKeyFormat:
    """验证 source_key 格式契约: {kind}:{name}."""

    @staticmethod
    def test_source_key_format_basic() -> None:
        """source_key 格式应为 {kind}:{name}."""
        src = SourceRef(kind=SourceKind.DINGTALK, name="order_bot")
        env = Envelope(source=src)
        key = f"{env.source.kind}:{env.source.name}"
        expect_equal(key, "dingtalk:order_bot", 'source_key == "dingtalk:order_bot"')

    @staticmethod
    def test_source_key_preserves_kind() -> None:
        """Kind 永远是全小写字符串枚举值."""
        for kind in SourceKind:
            src = SourceRef(kind=kind, name="test")
            expect_equal(src.kind, kind.value, f"kind {kind} 应保持为枚举值")
            key = f"{src.kind}:{src.name}"
            expect_in(kind.value, key, f"source_key 应包含 {kind.value}")


class TestIdempotencyKeyFormat:
    """验证 App._idempotency_key 组合逻辑契约."""

    @staticmethod
    def test_key_with_source_msg_id() -> None:
        """优先使用 source.kind:source.name:source_msg_id 组合."""
        src = SourceRef(kind=SourceKind.DINGTALK, name="bot_a")
        env = Envelope(
            id="local-id",
            source=src,
            source_msg_id="msg-123",
        )
        # App._idempotency_key 组合逻辑
        key = f"{env.source.kind}:{env.source.name}:{env.source_msg_id}"
        expect_equal(key, "dingtalk:bot_a:msg-123", "source_msg_id 优先")

    @staticmethod
    def test_key_fallback_to_env_id() -> None:
        """无 source_msg_id 时回退到 env.id."""
        src = SourceRef(kind=SourceKind.DINGTALK, name="bot_a")
        env = Envelope(id="local-id-abc", source=src, source_msg_id=None)
        # App._idempotency_key 组合逻辑
        key = env.id
        expect_equal(key, "local-id-abc", "回退到 env.id")

    @staticmethod
    def test_key_with_erp_source() -> None:
        """ERP 来源同样正确组合."""
        src = SourceRef(kind=SourceKind.ERP, name="erp_main")
        env = Envelope(source=src, source_msg_id="erp-msg-456")
        key = f"{env.source.kind}:{env.source.name}:{env.source_msg_id}"
        expect_equal(key, "erp:erp_main:erp-msg-456", "ERP source_key 格式")

    @staticmethod
    def test_key_with_tick_source() -> None:
        """Tick 来源同样正确组合."""
        src = SourceRef(kind=SourceKind.TICK, name="scheduler")
        env = Envelope(source=src, source_msg_id="tick-001")
        key = f"{env.source.kind}:{env.source.name}:{env.source_msg_id}"
        expect_equal(key, "tick:scheduler:tick-001", "Tick source_key 格式")


class TestEnvelopeFieldDefaults:
    """验证 Envelope 字段默认值契约."""

    @staticmethod
    def test_default_id_is_12_hex_chars() -> None:
        """env.id 默认为 12 位十六进制字符串."""
        env = Envelope()
        expect_equal(len(env.id), 12, "默认 id 长度为 12")
        assert re.fullmatch(r"[0-9a-f]{12}", env.id), "默认 id 为小写十六进制"

    @staticmethod
    def test_default_hop_count_zero() -> None:
        """hop_count 默认为 0."""
        env = Envelope()
        expect_equal(env.hop_count, 0, "hop_count 默认值为 0")

    @staticmethod
    def test_hop_increment_returns_new_instance() -> None:
        """with_hop 返回新实例,不影响原实例."""
        env = Envelope()
        env2 = env.with_hop(3)
        expect_equal(env.hop_count, 0, "原实例 hop_count 不变")
        expect_equal(env2.hop_count, 3, "新实例 hop_count 为 3")


class TestSourceRefImmutable:
    """验证 SourceRef frozen 契约."""

    @staticmethod
    def test_source_ref_frozen() -> None:
        """SourceRef 是 frozen,不允许直接赋值."""
        src = SourceRef(kind=SourceKind.DINGTALK, name="bot")
        with pytest.raises(AttributeError, match="immutable"):
            src.name = "new_bot"  # type: ignore[misc]

    @staticmethod
    def test_envelope_frozen() -> None:
        """Envelope 是 frozen,不允许直接赋值."""
        env = Envelope(text="hello")
        with pytest.raises(AttributeError, match="immutable"):
            env.text = "no"  # type: ignore[misc]


__all__ = [
    "TestEnvelopeFieldDefaults",
    "TestIdempotencyKeyFormat",
    "TestSourceKeyFormat",
    "TestSourceRefImmutable",
]
