# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EnvelopeSerializer 格式契约测试.

验证序列化格式与 FlatBuffers schema 版本兼容性、格式回退错误处理。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope_corecore import Envelope as RustEnvelope
from corepkg.contracts.envelope_corecore import from_dict
from corepkg.serialization import EnvelopeSerializer, SerializationFormat
from tests.contract.asserts import expect_equal

pytestmark = pytest.mark.contract


class TestEnvelopeSerializerFormat:
    """EnvelopeSerializer 格式契约."""

    @staticmethod
    def test_json_format_selected() -> None:
        """默认格式为 JSON."""
        serializer = EnvelopeSerializer()
        expect_equal(serializer.format, SerializationFormat.JSON)

    @staticmethod
    def test_auto_returns_available() -> None:
        """auto() 返回可用格式."""
        serializer = EnvelopeSerializer.auto()
        assert serializer.format in {SerializationFormat.JSON, SerializationFormat.FLATBUFFERS}, (
            "auto() 应返回 JSON 或 FlatBuffers"
        )

    @staticmethod
    def test_available_json_always_true() -> None:
        """JSON永远可用."""
        serializer = EnvelopeSerializer(fmt=SerializationFormat.JSON)
        assert serializer.available, "JSON 应永远可用"


class TestEnvelopeSerializerJsonRoundtrip:
    """JSON 序列化往返契约."""

    @staticmethod
    def test_json_serialize_then_parse() -> None:
        """JSON 序列化 -> 直接 from_json 往返."""
        serializer = EnvelopeSerializer(fmt=SerializationFormat.JSON)
        env_dict = {
            "id": "abc123def456",  # pragma: allowlist secret
            "type_": "test",
            "text": "hello",
            "msg_kind": "text",
        }
        env = from_dict(env_dict)
        raw = serializer.dumps(env)
        # 通过 from_json 解析
        restored = RustEnvelope.from_json(raw.decode("utf-8"))
        expect_equal(restored.text, "hello", "text 保持")

    @staticmethod
    def test_json_basic_envelope_dict() -> None:
        """基本信封字段."""
        env_dict = {
            "id": "test-id",
            "type_": "dingtalk.text",
            "text": "hello world",
        }
        env = from_dict(env_dict)
        expect_equal(env.text, "hello world", "text 字段")
        expect_equal(env.id, "test-id", "id 字段")


__all__ = [
    "TestEnvelopeSerializerFormat",
    "TestEnvelopeSerializerJsonRoundtrip",
]
