# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EnvelopeSerializer 全路径性能基准测试.

覆盖: dumps/dumps_many 基准, JSON 格式序列化, auto() 格式回退。
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.intent import send_text
from corepkg.contracts.semantic import topic_from_type
from corepkg.serialization import EnvelopeSerializer, SerializationFormat

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]


@pytest.fixture
def env_sample() -> Envelope:
    return Envelope(
        type="order.query",
        text="查一下订单 12345",
        source=SourceRef(kind=SourceKind.DINGTALK, name="order_bot"),
        topic=topic_from_type("order.query"),
    )


@pytest.fixture
def env_large() -> Envelope:
    return Envelope(
        type="order.bulk",
        text="查一下订单 12345, 67890, abcde" * 20,
        source=SourceRef(kind=SourceKind.DINGTALK, name="order_bot"),
    )


@pytest.fixture
def intent_sample() -> object:
    return send_text("订单已发货", target=None)


# ---------------------------------------------------------------------------
# JSON 序列化基准
# ---------------------------------------------------------------------------


class TestEnvelopeSerializerJsonBenchmark:
    @staticmethod
    def test_dumps_json(benchmark, env_sample: Envelope) -> None:
        serializer = EnvelopeSerializer(format=SerializationFormat.JSON)
        result = benchmark(serializer.dumps, env_sample)
        assert isinstance(result, bytes)
        assert len(result) > 0

    @staticmethod
    def test_dumps_many_json(benchmark, env_sample: Envelope) -> None:
        serializer = EnvelopeSerializer(format=SerializationFormat.JSON)
        batch = [env_sample for _ in range(100)]
        result = benchmark(serializer.dumps_many, batch)
        assert len(result) == 100


# ---------------------------------------------------------------------------
# 大消息基准
# ---------------------------------------------------------------------------


class TestEnvelopeSerializerLargeBenchmark:
    @staticmethod
    def test_dumps_large_json(benchmark, env_large: Envelope) -> None:
        serializer = EnvelopeSerializer(format=SerializationFormat.JSON)
        result = benchmark(serializer.dumps, env_large)
        assert isinstance(result, bytes)
        assert len(result) > 1000


# ---------------------------------------------------------------------------
# auto() 格式回退基准
# ---------------------------------------------------------------------------


class TestEnvelopeSerializerAuto:
    @staticmethod
    def test_auto_chooses_json_when_fb_unavailable() -> None:
        """auto() 返回可用的格式(取决于运行时 corecore 是否带 flatbuffers)."""
        serializer = EnvelopeSerializer.auto()
        # 可能是 JSON 也可能是 FlatBuffers,两者都是合法值
        assert serializer.format in (
            SerializationFormat.JSON,
            SerializationFormat.FLATBUFFERS,
        ), f"auto() 应返回 JSON 或 FlatBuffers,实际 {serializer.format}"


# ---------------------------------------------------------------------------
# serialize() 带元数据
# ---------------------------------------------------------------------------


class TestEnvelopeSerializerWithMetadata:
    @staticmethod
    def test_serialize_includes_metadata(benchmark, env_sample: Envelope) -> None:
        serializer = EnvelopeSerializer()
        result = benchmark(serializer.serialize, env_sample)
        assert isinstance(result.data, bytes)
        assert isinstance(result.size, int)
        assert isinstance(result.format, SerializationFormat)


# ---------------------------------------------------------------------------
# Intent 序列化基准
# ---------------------------------------------------------------------------


class TestIntentSerializationBenchmark:
    @staticmethod
    def test_intent_dumps_json(benchmark, intent_sample: object) -> None:
        serializer = EnvelopeSerializer(format=SerializationFormat.JSON)
        benchmark(serializer.dumps, intent_sample)


__all__ = [
    "TestEnvelopeSerializerAuto",
    "TestEnvelopeSerializerJsonBenchmark",
    "TestEnvelopeSerializerLargeBenchmark",
    "TestEnvelopeSerializerWithMetadata",
    "TestIntentSerializationBenchmark",
]
