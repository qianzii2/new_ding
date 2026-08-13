# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope / Intent / SemanticTopic 的 msgspec encode + decode 微基准.

仅在 PR 门禁外的 ``nightly`` job 跑;PR 触发时不会拉起(marker 隔离)。
"""

from __future__ import annotations

import msgspec
import pytest

from corepkg.contracts.envelope import Envelope, SemanticMeta, SourceRef, Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.semantic import topic_from_type

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]


@pytest.fixture(scope="module")
def env_sample() -> Envelope:
    """构造一个接近真实使用形态的 Envelope."""
    return Envelope(
        type="order.query",
        text="查一下订单 12345",
        source=SourceRef(kind="dingtalk", name="order_bot"),
        meta=SemanticMeta(topic=topic_from_type("order.query")),
    )


@pytest.fixture(scope="module")
def intent_sample() -> object:
    """构造一个接近真实使用形态的 Intent."""
    return send_text("订单 12345 已发货", target=Target(kind="bot", name="default"))


class TestEnvelopeSerialization:
    @staticmethod
    def test_encode(benchmark, env_sample: Envelope) -> None:
        result = benchmark(msgspec.json.encode, env_sample)
        assert isinstance(result, bytes)

    @staticmethod
    def test_decode(benchmark, env_sample: Envelope) -> None:
        raw = msgspec.json.encode(env_sample)
        benchmark(msgspec.json.decode, raw, type=Envelope)

    @staticmethod
    def test_roundtrip(benchmark, env_sample: Envelope) -> None:
        def _roundtrip() -> Envelope:
            return msgspec.json.decode(msgspec.json.encode(env_sample), type=Envelope)

        benchmark(_roundtrip)


__all__ = ["TestEnvelopeSerialization"]
