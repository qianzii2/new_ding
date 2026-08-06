# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""AuditFileSink 单元测试.

覆盖:
- JSONL 文件写入 (异步)
- 按日期切分
- 序列化异常兜底 (datetime / Decimal 等不可 JSON 化类型)
- sink 异常隔离 (IO 错误不抛)
- install() 注册并返回 sink 实例
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from adapters.audit.file_sink import AuditFileSink, install
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import AuditLogRaised


def _make_event(
    *,
    action: str = "order.queried",
    payload: dict | None = None,
    ts: float | None = None,
    env_id: str = "env_123",
    trace_id: str = "trace_456",
) -> AuditLogRaised:
    return AuditLogRaised(
        action=action,
        payload=payload if payload is not None else {"order_id": "123"},
        env_id=env_id,
        trace_id=trace_id,
        timestamp=ts if ts is not None else datetime.now(tz=UTC).timestamp(),
    )


class _TestAuditFileSinkBasic:
    @staticmethod
    async def test_writes_jsonl_line(tmp_path: Path) -> None:
        sink = AuditFileSink(dir=str(tmp_path))
        await sink.on_audit(_make_event())

        files = list(tmp_path.glob("audit-*.jsonl"))
        assert len(files) == 1

        content = files[0].read_text(encoding="utf-8")
        lines = content.strip().split("\n")
        assert len(lines) == 1

        record = json.loads(lines[0])
        assert record["action"] == "order.queried"
        assert record["payload"] == {"order_id": "123"}
        assert record["env_id"] == "env_123"
        assert record["trace_id"] == "trace_456"

    @staticmethod
    async def test_appends_multiple_events(tmp_path: Path) -> None:
        sink = AuditFileSink(dir=str(tmp_path))

        for i in range(3):
            await sink.on_audit(_make_event(action=f"event.{i}"))

        files = list(tmp_path.glob("audit-*.jsonl"))
        content = files[0].read_text(encoding="utf-8")
        lines = [ln for ln in content.strip().split("\n") if ln]
        assert len(lines) == 3

        actions = [json.loads(ln)["action"] for ln in lines]
        assert actions == ["event.0", "event.1", "event.2"]


class _TestAuditFileSinkDateSplit:
    @staticmethod
    async def test_different_dates_different_files(tmp_path: Path) -> None:
        sink = AuditFileSink(dir=str(tmp_path))

        # 同一 sink,两个不同 timestamp (跨日)
        ts_day1 = datetime(2026, 8, 1, 10, 0, 0).timestamp()
        ts_day2 = datetime(2026, 8, 5, 10, 0, 0).timestamp()

        await sink.on_audit(_make_event(action="a", ts=ts_day1))
        await sink.on_audit(_make_event(action="b", ts=ts_day2))

        files = sorted(tmp_path.glob("audit-*.jsonl"))
        assert len(files) == 2
        assert "2026-08-01" in files[0].name
        assert "2026-08-05" in files[1].name


class _TestAuditFileSinkSerializationFallback:
    @staticmethod
    async def test_datetime_payload_serialized_via_default(tmp_path: Path) -> None:
        sink = AuditFileSink(dir=str(tmp_path))
        await sink.on_audit(
            _make_event(
                payload={
                    "order_id": "123",
                    "created_at": datetime(2026, 8, 5, 10, 0, 0, tzinfo=UTC),
                },
            )
        )

        content = (tmp_path / f"audit-{datetime.now():%Y-%m-%d}.jsonl").read_text(encoding="utf-8")
        record = json.loads(content.strip())
        # datetime 经 default=str 序列化为 ISO 字符串
        assert "2026-08-05" in record["payload"]["created_at"]

    @staticmethod
    async def test_decimal_payload_serialized_via_default(tmp_path: Path) -> None:
        sink = AuditFileSink(dir=str(tmp_path))
        await sink.on_audit(_make_event(payload={"price": Decimal("99.99")}))

        content = (tmp_path / f"audit-{datetime.now():%Y-%m-%d}.jsonl").read_text(encoding="utf-8")
        record = json.loads(content.strip())
        assert record["payload"]["price"] == "99.99"


class _TestAuditFileSinkErrorIsolation:
    @staticmethod
    async def test_io_error_does_not_propagate(tmp_path: Path, monkeypatch) -> None:
        """IO 异常被吞,不影响调用方 (EventBus._safe 也会兜底,这里测 sink 自洽)."""
        sink = AuditFileSink(dir=str(tmp_path))

        # 模拟 aiofiles.open 抛 OSError
        import aiofiles

        real_open = aiofiles.open

        def boom(*args, **kwargs):
            raise OSError("simulated disk full")

        monkeypatch.setattr(aiofiles, "open", boom)

        # 不应抛
        await sink.on_audit(_make_event())

        monkeypatch.setattr(aiofiles, "open", real_open)


class _TestInstallHelper:
    @staticmethod
    def test_install_subscribes_to_bus() -> None:
        bus = EventBus()
        install(bus, dir="/tmp/test-audit-install")
        try:
            assert bus.subscriber_count(AuditLogRaised) == 1
        finally:
            # 测试清理
            import shutil

            shutil.rmtree("/tmp/test-audit-install", ignore_errors=True)


class _TestAuditFileSinkTimestampSentinel:
    """``timestamp=0.0`` (默认值) 表示未设置,不应写到 1970-01-01 文件.

    修 bug: 原代码 ``event.timestamp or datetime.now().timestamp()`` -- 0.0 falsy,
    但 0.0 是合法 (epoch) 浮点; 当前默认 field 值也是 0.0. 这里要求 ``> 0`` 才视为
    "已设置", 0.0 走 datetime.now() 兜底.
    """

    @staticmethod
    async def test_timestamp_zero_falls_back_to_today(tmp_path: Path) -> None:
        from datetime import datetime

        sink = AuditFileSink(dir=str(tmp_path))
        ev = AuditLogRaised(
            action="x",
            payload={"k": "v"},
            env_id="e1",
            trace_id="t1",
            timestamp=0.0,  # 默认值, 等价 "未设置"
        )

        await sink.on_audit(ev)

        # file_sink 用 datetime.fromtimestamp(ts) 不带 tz, 走本地时区
        # 默认字段 0.0 -> 走 datetime.now() 兜底 -> 同样本地时区
        today_str = datetime.now().strftime("%Y-%m-%d")
        files = list(tmp_path.glob("audit-*.jsonl"))
        # 不应出现 1970-01-01 文件
        assert files, "应至少写一个文件"
        assert all("1970-01-01" not in f.name for f in files), (
            f"timestamp=0.0 不应写到 1970-01-01.jsonl, got {files}"
        )
        # 而是应该写到当天 (本地时间)
        assert any(today_str in f.name for f in files), (
            f"timestamp=0.0 应兜底到当天 {today_str}, got {files}"
        )

    @staticmethod
    async def test_timestamp_positive_uses_event_timestamp(tmp_path: Path) -> None:
        """``timestamp > 0`` 时, 使用事件 timestamp, 不被 datetime.now() 覆盖."""
        sink = AuditFileSink(dir=str(tmp_path))
        # 选一个历史上明确的天
        specific_ts = datetime(2024, 3, 15, 10, 0, 0).timestamp()
        assert specific_ts > 0

        ev = AuditLogRaised(
            action="x",
            payload={"k": "v"},
            env_id="e1",
            trace_id="t1",
            timestamp=specific_ts,
        )

        await sink.on_audit(ev)

        files = list(tmp_path.glob("audit-*.jsonl"))
        assert len(files) == 1
        # 必须写到 2024-03-15, 不能因为 datetime.now() 跑到今天
        assert "2024-03-15" in files[0].name

    @staticmethod
    async def test_timestamp_default_field_writes_to_today(tmp_path: Path) -> None:
        """AuditLogRaised() 不传 timestamp, 用 field 默认 0.0 -> 仍写到当日."""
        sink = AuditFileSink(dir=str(tmp_path))
        ev = AuditLogRaised(action="x", payload={"k": "v"})  # timestamp=0.0 默认

        await sink.on_audit(ev)

        today_str = datetime.now().strftime("%Y-%m-%d")
        files = list(tmp_path.glob("audit-*.jsonl"))
        assert any(today_str in f.name for f in files)


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestAuditFileSinkBasic = _TestAuditFileSinkBasic
TestAuditFileSinkDateSplit = _TestAuditFileSinkDateSplit
TestAuditFileSinkSerializationFallback = _TestAuditFileSinkSerializationFallback
TestAuditFileSinkErrorIsolation = _TestAuditFileSinkErrorIsolation
TestAuditFileSinkTimestampSentinel = _TestAuditFileSinkTimestampSentinel
TestInstallHelper = _TestInstallHelper


__all__ = [
    "TestAuditFileSinkBasic",
    "TestAuditFileSinkDateSplit",
    "TestAuditFileSinkErrorIsolation",
    "TestAuditFileSinkSerializationFallback",
    "TestAuditFileSinkTimestampSentinel",
    "TestInstallHelper",
]
