# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Trace 与审计测试: 序列化往返 + 采样策略 + 审计日志.

参照 Event Sourcing 模式:
- 序列化往返: 关键字段无损
- 采样策略: 错误必留 + 概率采样
- 审计日志: AuditLogRaised 事件字段完整性
"""

from __future__ import annotations

import time

import msgspec

from corepkg.crosscutting.trace_store import DispatchTrace, TraceStore
from corepkg.runtime.events import AuditLogRaised


class TestTraceSerialization:
    """Trace 序列化往返."""

    @staticmethod
    def test_dispatch_trace_to_json() -> None:
        """DispatchTrace 可以序列化为 JSON 字符串."""
        trace = DispatchTrace(
            trace_id="t1",
            env_id="e1",
            env_type="dingtalk.message",
            source=None,
            text="hello",
            received_at=1000.0,
            duration_ms=500,
        )
        json_str = trace.to_json()
        assert isinstance(json_str, str)
        assert "t1" in json_str
        assert "e1" in json_str
        assert "dingtalk.message" in json_str

    @staticmethod
    def test_dispatch_trace_roundtrip() -> None:
        """DispatchTrace msgspec 序列化往返: 关键字段无损."""
        original = DispatchTrace(
            trace_id="tid-001",
            env_id="eid-001",
            env_type="order.query",
            source={"kind": "dingtalk", "name": "bot1"},
            text="查询订单",
            received_at=1700000000.0,
            matched_specs=["order_query"],
            intents=[{"kind": "send_text", "text": "订单状态: 已发货"}],
            errors=["handler timeout"],
            duration_ms=120,
        )
        encoded = msgspec.json.encode(original)
        decoded = msgspec.json.decode(encoded, type=DispatchTrace)

        assert decoded.trace_id == original.trace_id
        assert decoded.env_id == original.env_id
        assert decoded.env_type == original.env_type
        assert decoded.text == original.text
        assert decoded.duration_ms == original.duration_ms
        assert decoded.errors == original.errors
        assert decoded.matched_specs == original.matched_specs

    @staticmethod
    def test_dispatch_trace_empty_fields() -> None:
        """空字段的 DispatchTrace 可以正常序列化."""
        trace = DispatchTrace(
            trace_id="t1",
            env_id="e1",
            env_type="",
            source=None,
            text="",
            received_at=0.0,
        )
        encoded = msgspec.json.encode(trace)
        decoded = msgspec.json.decode(encoded, type=DispatchTrace)
        assert decoded.trace_id == "t1"
        assert decoded.intents == []
        assert decoded.errors == []


class TestTraceSampling:
    """Trace 采样策略."""

    @staticmethod
    def test_full_sample_rate() -> None:
        """sample_rate=1.0 时始终采样."""
        import random
        store = TraceStore(sample_rate=1.0, rng=random.Random(42))
        trace = DispatchTrace(
            trace_id="t1", env_id="e1", env_type="", source=None,
            text="", received_at=0.0,
        )
        assert store._should_persist(trace), "全采样应始终保留"

    @staticmethod
    def test_error_always_kept() -> None:
        """有错误时即使采样率低也保留."""
        import random
        store = TraceStore(sample_rate=0.0, always_keep_errors=True, rng=random.Random(42))
        trace = DispatchTrace(
            trace_id="t1", env_id="e1", env_type="", source=None,
            text="", received_at=0.0, errors=["oops"],
        )
        assert store._should_persist(trace), "有错误必须保留"

    @staticmethod
    def test_zero_sample_rate_drops_no_error() -> None:
        """sample_rate=0 且无错误时丢弃."""
        import random
        store = TraceStore(sample_rate=0.0, always_keep_errors=True, rng=random.Random(42))
        trace = DispatchTrace(
            trace_id="t1", env_id="e1", env_type="", source=None,
            text="", received_at=0.0,
        )
        assert not store._should_persist(trace), "采样率0应丢弃无错误trace"

    @staticmethod
    def test_sampling_stats() -> None:
        """采样统计信息包含预期字段."""
        import random
        store = TraceStore(sample_rate=0.5, rng=random.Random(42))
        stats = store.sampling_stats
        assert "total" in stats
        assert "sampled" in stats
        assert "dropped" in stats
        assert "errors" in stats


class TestAuditLog:
    """审计日志事件."""

    @staticmethod
    def test_audit_log_raised_fields() -> None:
        """AuditLogRaised 事件字段正确."""
        ts = time.time()
        event = AuditLogRaised(
            action="order.created",
            payload={"order_id": "12345", "user": "张三"},
            env_id="env-001",
            trace_id="trace-001",
            timestamp=ts,
        )
        assert event.action == "order.created"
        assert event.payload == {"order_id": "12345", "user": "张三"}
        assert event.env_id == "env-001"
        assert event.trace_id == "trace-001"
        assert event.timestamp == ts

    @staticmethod
    def test_audit_log_empty_payload() -> None:
        """空 payload 的审计事件正常."""
        event = AuditLogRaised(
            action="empty.test",
            payload={},
            env_id="e1",
            trace_id="t1",
            timestamp=0.0,
        )
        assert event.payload == {}
        assert event.action == "empty.test"

    @staticmethod
    def test_audit_log_serialization() -> None:
        """AuditLogRaised 可以序列化往返."""
        original = AuditLogRaised(
            action="order.created",
            payload={"order_id": "12345"},
            env_id="env-001",
            trace_id="trace-001",
            timestamp=1700000000.0,
        )
        encoded = msgspec.json.encode(original)
        decoded = msgspec.json.decode(encoded, type=AuditLogRaised)

        assert decoded.action == original.action
        assert decoded.payload == original.payload
        assert decoded.env_id == original.env_id
        assert decoded.trace_id == original.trace_id
        assert decoded.timestamp == original.timestamp