# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TraceStore + DispatchTrace 单元测试."""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.crosscutting.trace_store import DispatchTrace, TraceStore
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_len,
    expect_none,
    expect_not_none,
    expect_true,
)


def _env(
    trace_id: str = "",
    text: str = "hello",
    source_name: str = "bot1",
) -> Envelope:
    return Envelope(
        type="test.event",
        text=text,
        trace_id=trace_id,
        source=SourceRef(kind=SourceKind.DINGTALK, name=source_name),
    )


class _TestDispatchTraceBasics:
    @staticmethod
    def test_dispatch_trace_is_frozen() -> None:
        t = DispatchTrace(
            trace_id="tid",
            env_id="eid",
            env_type="event",
            source=None,
            text="hello",
            received_at=0.0,
        )
        with pytest.raises(TypeError):
            object.__setattr__(t, "trace_id", "other")

    @staticmethod
    def test_dispatch_trace_default_fields() -> None:
        t = DispatchTrace(
            trace_id="tid",
            env_id="eid",
            env_type="event",
            source=None,
            text="hello",
            received_at=0.0,
        )
        expect_equal(t.matched_specs, [], "matched_specs defaults to []")
        expect_equal(t.intents, [], "intents defaults to []")
        expect_equal(t.actual_sends, [], "actual_sends defaults to []")
        expect_equal(t.errors, [], "errors defaults to []")
        expect_equal(t.duration_ms, 0, "duration_ms defaults to 0")


class _TestDispatchTraceToJson:
    @staticmethod
    def test_to_json_returns_valid_utf8() -> None:
        t = DispatchTrace(
            trace_id="tid123",
            env_id="eid456",
            env_type="test",
            source={"kind": "dingtalk", "name": "bot1"},
            text="hello world",
            received_at=1700000000.0,
        )
        s = t.to_json()
        expect_is(type(s), str, "to_json returns str")
        parsed = json.loads(s)
        expect_equal(parsed["trace_id"], "tid123")
        expect_equal(parsed["env_id"], "eid456")
        expect_equal(parsed["text"], "hello world")

    @staticmethod
    def test_to_json_roundtrip() -> None:
        t = DispatchTrace(
            trace_id="tid",
            env_id="eid",
            env_type="event",
            source={"kind": "dingtalk", "name": "bot1"},
            text="test",
            received_at=0.0,
            matched_specs=["handler1"],
            intents=[{"kind": "send_text", "target": "bob"}],
            actual_sends=[{"success": True}],
            errors=[],
            duration_ms=42,
        )
        s = t.to_json()
        parsed = json.loads(s)
        expect_equal(parsed["matched_specs"], ["handler1"])
        expect_len(parsed["intents"], 1)
        expect_equal(parsed["duration_ms"], 42)


class _TestTraceStoreBegin:
    @staticmethod
    def test_begin_generates_trace_id_when_empty() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        expect_not_none(tid, "begin returns trace_id")
        expect_len(tid, 12, "generated id is 12 chars")

    @staticmethod
    def test_begin_reuses_existing_trace_id() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="preset123")
        tid = store.begin(env)
        expect_equal(tid, "preset123", "reuses existing trace_id")

    @staticmethod
    def test_begin_creates_active_trace() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        expect_equal(store.active_count, 1, "one active trace")
        expect_is(tid in store._active, True, "trace stored by returned tid")

    @staticmethod
    def test_begin_captures_env_fields() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="captest", text="hello world", source_name="testbot")
        tid = store.begin(env)
        active = store._active[tid]
        expect_equal(active.env_id, env.id)
        expect_equal(active.env_type, env.type)
        expect_equal(active.text, "hello world")
        expect_not_none(active.source, "source is captured")


class _TestTraceStoreRecord:
    @staticmethod
    def test_record_match_appends_spec() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        store.record(tid, kind="match", spec="handler_one")
        store.record(tid, kind="match", spec="handler_two")
        active = store._active[tid]
        expect_equal(active.matched_specs, ["handler_one", "handler_two"])

    @staticmethod
    def test_record_intent_appends_intent() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        store.record(tid, kind="intent", intent={"kind": "send_text", "text": "hi"})
        active = store._active[tid]
        expect_len(active.intents, 1)
        expect_equal(active.intents[0]["kind"], "send_text")

    @staticmethod
    def test_record_send_result_appends_result() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        store.record(tid, kind="send_result", result={"success": True})
        active = store._active[tid]
        expect_len(active.actual_sends, 1)
        expect_true(active.actual_sends[0]["success"], "send_result recorded")

    @staticmethod
    def test_record_error_appends_error() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        store.record(tid, kind="error", error="connection timeout")
        active = store._active[tid]
        expect_equal(active.errors, ["connection timeout"])

    @staticmethod
    def test_record_unknown_kind_ignored() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        store.record(tid, kind="unknown_kind", foo="bar")
        active = store._active[tid]
        expect_equal(active.matched_specs, [])
        expect_equal(active.intents, [])

    @staticmethod
    def test_record_unknown_trace_id_noop() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        store.record("nonexistent", kind="match", spec="h1")
        expect_equal(store.active_count, 0)


class _TestTraceStoreEnd:
    _FROZEN_DATE = "2026-07-23"

    @staticmethod
    def test_end_persists_to_file(tmp_path: Path) -> None:
        store = TraceStore(root=str(tmp_path), today=lambda: _TestTraceStoreEnd._FROZEN_DATE)
        env = _env(trace_id="")
        tid = store.begin(env)
        store.record(tid, kind="match", spec="handler1")
        store.end(tid)
        expect_equal(store.active_count, 0, "trace removed from active")
        date_dir = tmp_path / _TestTraceStoreEnd._FROZEN_DATE
        assert date_dir.exists(), "date directory created"
        files = list(date_dir.glob("*.json"))
        expect_len(files, 1, "one trace file created")

    @staticmethod
    def test_end_calculates_duration(tmp_path: Path) -> None:
        store = TraceStore(root=str(tmp_path), today=lambda: _TestTraceStoreEnd._FROZEN_DATE)
        env = _env(trace_id="")
        tid = store.begin(env)
        time.sleep(0.01)
        store.end(tid)
        date_dir = tmp_path / _TestTraceStoreEnd._FROZEN_DATE
        content = (date_dir / f"{tid}.{env.id}.json").read_text()
        parsed = json.loads(content)
        expect_true(parsed["duration_ms"] >= 10, "duration_ms >= 10ms")

    @staticmethod
    def test_end_unknown_trace_id_noop() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        store.end("nonexistent_trace")
        expect_equal(store.active_count, 0)

    @staticmethod
    def test_end_uses_existing_trace_id(tmp_path: Path) -> None:
        store = TraceStore(root=str(tmp_path), today=lambda: _TestTraceStoreEnd._FROZEN_DATE)
        env = _env(trace_id="preset456")
        tid = store.begin(env)
        expect_equal(tid, "preset456")
        store.end(tid)
        date_dir = tmp_path / _TestTraceStoreEnd._FROZEN_DATE
        expect_true(
            (date_dir / f"preset456.{env.id}.json").exists(), "preset456.{env_id}.json exists"
        )


class _TestTraceStoreActiveCount:
    @staticmethod
    def test_active_count_starts_at_zero() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        expect_equal(store.active_count, 0)

    @staticmethod
    def test_active_count_increments_on_begin() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        store.begin(env)
        expect_equal(store.active_count, 1)

    @staticmethod
    def test_active_count_decrements_on_end() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env = _env(trace_id="")
        tid = store.begin(env)
        store.end(tid)
        expect_equal(store.active_count, 0)

    @staticmethod
    def test_active_count_reflects_trace_count() -> None:
        store = TraceStore(root=tempfile.mkdtemp())
        env1 = _env(trace_id="")
        env2 = _env(trace_id="")
        tid1 = store.begin(env1)
        store.begin(env2)
        expect_equal(store.active_count, 2)
        store.end(tid1)
        expect_equal(store.active_count, 1)


class _TestSourceToBuiltins:
    @staticmethod
    def test_source_none_returns_none() -> None:
        from corepkg.crosscutting.trace_store import _source_to_builtins

        expect_none(_source_to_builtins(None))


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestDispatchTraceBasics = _TestDispatchTraceBasics
TestDispatchTraceToJson = _TestDispatchTraceToJson
TestTraceStoreBegin = _TestTraceStoreBegin
TestTraceStoreRecord = _TestTraceStoreRecord
TestTraceStoreEnd = _TestTraceStoreEnd
TestTraceStoreActiveCount = _TestTraceStoreActiveCount
TestSourceToBuiltins = _TestSourceToBuiltins
