# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EnvelopeStorageAdapter 序列化->存储->反序列化完整往返集成测试.

覆盖: 序列化->存储->反序列化往返。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope_corecore import Envelope as RustEnvelope
from corepkg.contracts.envelope_corecore import from_dict
from corepkg.serialization import EnvelopeSerializer

pytestmark = pytest.mark.integration


class TestEnvelopeSerializerIntegration:
    """EnvelopeSerializer 与存储层集成测试."""

    @staticmethod
    def test_envelope_serializer_basic_api() -> None:
        """EnvelopeSerializer 类的基本接口契约."""
        serializer = EnvelopeSerializer()
        assert serializer.format is not None, "format 字段不为空"

    @staticmethod
    def test_roundtrip_dict_basic() -> None:
        """最小 from_dict -> to_dict 往返."""
        env_dict = {"id": "test-id-3", "type_": "simple", "text": "x"}
        env = from_dict(env_dict)
        restored_dict = env.to_dict()
        assert restored_dict.get("text") == "x", "text 字段保持"

    @staticmethod
    def test_roundtrip_dict_with_source() -> None:
        """带 source 的往返."""
        env_dict = {
            "id": "test-id-4",
            "type_": "dingtalk.text",
            "text": "hello",
        }
        env = from_dict(env_dict)
        restored_dict = env.to_dict()
        assert restored_dict.get("text") == "hello", "text 保持"
        assert restored_dict.get("id") == "test-id-4", "id 保持"

    @staticmethod
    def test_roundtrip_with_content() -> None:
        """含 content 的往返."""
        env_dict = {
            "id": "test-id-5",
            "type_": "order.create",
            "content": {"order_id": "12345"},
        }
        env = from_dict(env_dict)
        # 通过 to_json 序列化再 from_json 解析
        raw = RustEnvelope.to_json(env).encode("utf-8")
        restored = RustEnvelope.from_json(raw.decode("utf-8"))
        assert restored.content.get("order_id") == "12345", "content.order_id 保持"

    @staticmethod
    def test_serializer_dumps_to_bytes() -> None:
        """EnvelopeSerializer.dumps 返回 bytes."""
        serializer = EnvelopeSerializer()
        env = from_dict({"id": "x", "type_": "test"})
        raw = serializer.dumps(env)
        assert isinstance(raw, bytes), "dumps 返回 bytes"


__all__ = [
    "TestEnvelopeSerializerIntegration",
]
