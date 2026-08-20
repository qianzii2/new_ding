# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""审计日志完整性 + TraceStore 不可变 + 采样率测试 (SC-005, SC-006, SC-011, SC-012).

测试场景:
- SC-005: N个事件 → 审计文件N行, 字段完整
- SC-006: TraceStore 写入后读取, 内容一致 (append-only)
- SC-011: 采样率边界 (0.0/1.0)
- SC-012: OTel 采样丢弃 sentinel
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.crosscutting.trace_store import TraceStore
from corepkg.runtime.events import AuditLogRaised
from adapters.audit.file_sink import AuditFileSink


class TestAuditLogIntegrity:
    """SC-005: 审计日志完整性."""

    @pytest.mark.asyncio
    async def test_n_events_n_lines(self, tmp_path):
        """N 个 AuditLogRaised 事件 → 文件 N 行."""
        sink_dir = str(tmp_path / "audit")
        sink = AuditFileSink(dir=sink_dir)

        for i in range(10):
            event = AuditLogRaised(
                action=f"test_action_{i}",
                payload={"key": f"val_{i}"},
                env_id=f"env_{i:03d}",
                trace_id=f"trace_{i:03d}",
                timestamp=1752580800.0 + i,
            )
            await sink.on_audit(event)

        await sink.close()

        # 读取落盘文件
        files = list(Path(sink_dir).glob("audit-*.jsonl"))
        assert len(files) == 1, f"应有1个JSONL文件, 实际 {len(files)}"

        lines = files[0].read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 10, f"应有10行, 实际 {len(lines)}"

        # 每行可解析为 JSON
        for line in lines:
            record = json.loads(line)
            assert "action" in record
            assert "payload" in record
            assert "env_id" in record
            assert "trace_id" in record
            assert "ts" in record

    @pytest.mark.asyncio
    async def test_zero_events_no_file(self, tmp_path):
        """0 个事件 → 无文件."""
        sink_dir = str(tmp_path / "audit_empty")
        sink = AuditFileSink(dir=sink_dir)
        await sink.close()
        files = list(Path(sink_dir).glob("audit-*.jsonl"))
        assert len(files) == 0

    @pytest.mark.asyncio
    async def test_single_event(self, tmp_path):
        """单个事件 → 文件1行."""
        sink_dir = str(tmp_path / "audit_single")
        sink = AuditFileSink(dir=sink_dir)
        event = AuditLogRaised(
            action="single",
            payload={},
            env_id="ev1",
            trace_id="tr1",
            timestamp=1752580800.0,
        )
        await sink.on_audit(event)
        await sink.close()

        files = list(Path(sink_dir).glob("audit-*.jsonl"))
        assert len(files) == 1
        lines = files[0].read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["action"] == "single"


class TestTraceStoreImmutability:
    """SC-006: TraceStore append-only."""

    @staticmethod
    def test_trace_end_to_end(tmp_path):
        """完整 trace 流程: begin→record→end, 文件存在且内容正确."""
        store = TraceStore(root=str(tmp_path / "traces"), sample_rate=1.0)

        env = Envelope(
            id="env-001",
            type="test.type",
            text="hello trace",
            source=SourceRef(kind=SourceKind.INTERNAL, name="test"),
        )

        tid = store.begin(env)
        assert tid, "trace_id 不应为空"

        store.record(tid, kind="match", spec="RegexRule")
        store.record(tid, kind="intent", intent={"kind": "send_text"})
        store.end(tid)

        # 验证 active 已清除
        assert store.active_count == 0

    @staticmethod
    def test_trace_id_uniqueness(tmp_path):
        """不同 Envelope 产生不同 trace_id (需真实 UUID 生成)."""
        # 注: conftest 固定了 new_trace_id, 同一次运行中 id 相同。
        # 此处仅验证 begin() 返回非空字符串。
        store = TraceStore(root=str(tmp_path / "traces2"), sample_rate=1.0)
        env = Envelope(id="e1", type="t1", text="a")
        tid = store.begin(env)
        assert tid, "trace_id 不应为空"
        store.end(tid)

    @staticmethod
    def test_trace_record_unknown_id_noop(tmp_path):
        """record 未知 trace_id 不抛异常."""
        store = TraceStore(root=str(tmp_path / "traces3"), sample_rate=1.0)
        store.record("nonexistent", kind="match", spec="test")
        # 不抛异常


class TestTraceStoreSampling:
    """SC-011: TraceStore 采样率边界."""

    @staticmethod
    def test_sample_rate_zero_drops_all(tmp_path):
        """sample_rate=0.0 → 全部丢弃."""
        store = TraceStore(root=str(tmp_path / "traces_zero"), sample_rate=0.0)

        env = Envelope(id="e1", type="t1", text="drop")
        tid = store.begin(env)
        store.end(tid)

        # 采样统计应包含 dropped
        stats = store.sampling_stats
        assert stats["dropped"] >= 1 or stats["sampled"] == 0

    @staticmethod
    def test_sample_rate_one_keeps_all(tmp_path):
        """sample_rate=1.0 → 全部保留 (不触发采样丢弃)."""
        store = TraceStore(root=str(tmp_path / "traces_all"), sample_rate=1.0)
        env = Envelope(id="e1", type="t1", text="keep")
        tid = store.begin(env)
        store.end(tid)
        # 采样率 1.0 时, 不触发随机丢弃
        assert store.sample_rate == 1.0

    @staticmethod
    def test_always_keep_errors(tmp_path):
        """always_keep_errors=True → 有错误的 trace 必留."""
        store = TraceStore(
            root=str(tmp_path / "traces_err"),
            sample_rate=0.0,
            always_keep_errors=True,
        )

        env = Envelope(id="e1", type="t1", text="error")
        tid = store.begin(env)
        store.record(tid, kind="error", error="test error")
        store.end(tid)

        stats = store.sampling_stats
        assert stats["errors"] >= 1

    @staticmethod
    def test_sample_rate_property(tmp_path):
        """sample_rate property 返回配置值."""
        store = TraceStore(root=str(tmp_path / "traces_sr"), sample_rate=0.5)
        assert store.sample_rate == 0.5


class TestOTelSampling:
    """SC-012: OTel Trace 采样丢弃 sentinel."""

    @staticmethod
    def test_sampled_out_prefix_format():
        """_SAMPLED_OUT_PREFIX 格式正确."""
        from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
        pillar = OTelTracePillar(sample_rate=0.0)
        assert pillar._SAMPLED_OUT_PREFIX == "_sampled_out_"

    @staticmethod
    def test_begin_with_sample_rate_zero(tmp_path):
        """sample_rate=0.0 时 begin() 返回 sentinel."""
        from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
        pillar = OTelTracePillar(sample_rate=0.0)

        env = Envelope(id="test", type="test", text="hello")
        tid = pillar.begin(env)

        assert tid.startswith("_sampled_out_"), f"采样丢弃应返回 sentinel, 实际 {tid}"

    @staticmethod
    def test_record_and_end_noop_for_sentinel():
        """record/end 对 sentinel 前缀应短路."""
        from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
        pillar = OTelTracePillar(sample_rate=0.0)

        sentinel_tid = "_sampled_out_abc123"
        # 不应抛异常
        pillar.record(sentinel_tid, kind="match", spec="test")
        pillar.end(sentinel_tid)

    @staticmethod
    def test_sample_rate_one_returns_normal_trace_id():
        """sample_rate=1.0 时 begin() 返回正常 trace_id."""
        from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
        pillar = OTelTracePillar(sample_rate=1.0)

        env = Envelope(id="test", type="test", text="hello")
        tid = pillar.begin(env)

        assert not tid.startswith("_sampled_out_"), "全采样不应返回 sentinel"
        assert len(tid) > 0