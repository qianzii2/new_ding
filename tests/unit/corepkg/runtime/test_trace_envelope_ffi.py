# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: TraceWriter + EnvelopeBuilder."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from corecore import TraceWriter, DingtalkMessageParser, ErpMessageParser


class TestTraceWriterFFI:
    """TraceWriter write/flush/records_written/close."""

    def test_write_and_flush(self, tmp_path: Path):
        root = str(tmp_path / "traces")
        w = TraceWriter(root, flush_every=10)
        w.write("t1", "e1", json.dumps({"t": True}).encode())
        w.flush()
        assert w.records_written() == 1

    def test_write_multiple(self, tmp_path: Path):
        root = str(tmp_path / "traces")
        w = TraceWriter(root, flush_every=2)
        p = json.dumps({"t": 1}).encode()
        w.write("t1", "e1", p)
        w.write("t2", "e2", p)
        w.flush()
        assert w.records_written() == 2

    def test_flush_every_zero_rejected(self, tmp_path: Path):
        with pytest.raises(ValueError, match="flush_every"):
            TraceWriter(str(tmp_path / "t"), flush_every=0)

    def test_close(self, tmp_path: Path):
        w = TraceWriter(str(tmp_path / "traces"), flush_every=10)
        w.write("t1", "e1", json.dumps({"x": 1}).encode())
        w.close()
        assert w.records_written() == 1


class TestDingtalkParserFFI:
    """DingtalkMessageParser parse_dict 字段提取."""

    def test_parse_text(self):
        p = DingtalkMessageParser()
        r = p.parse_dict({
            "msgtype": "text", "text": {"content": "hello"},
            "senderStaffId": "u1", "senderNick": "Alice", "msgId": "m1",
        })
        assert r.type_ == "dingtalk.text"
        assert r.text == "hello"
        assert r.sender_id == "u1"
        assert r.sender_name == "Alice"

    def test_parse_json(self):
        p = DingtalkMessageParser()
        r = p.parse(json.dumps({
            "msgtype": "image", "text": {"content": "pic"},
            "senderId": "u2", "senderNick": "Bob", "messageId": "m2",
        }))
        assert r.type_ == "dingtalk.image"
        assert r.text == "pic"

    def test_parse_unknown_type(self):
        p = DingtalkMessageParser()
        r = p.parse_dict({"msgtype": "x", "text": {"content": "y"}})
        assert r.type_ == "dingtalk.x"


class TestErpParserFFI:
    """ErpMessageParser parse 字段提取."""

    def test_parse_dict(self):
        p = ErpMessageParser()
        r = p.parse_dict({
            "type": "order_status", "payload": {"content": "ok"},
            "from": "sys", "fromName": "ERP", "id": "e1",
        })
        assert r.type_ == "erp.order_status"
        assert r.text == "ok"
        assert r.sender_id == "sys"
        assert r.source_msg_id == "e1"

    def test_parse_json(self):
        p = ErpMessageParser()
        r = p.parse(json.dumps({
            "event": "alert", "message": "disk full",
            "sender": "monitor", "senderName": "Monitor",
        }))
        assert r.type_ == "erp.alert"
        assert r.text == "disk full"

    def test_parse_unknown(self):
        p = ErpMessageParser()
        r = p.parse_dict({"data": "no type"})
        assert r.type_ == "erp.unknown"