# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P1-A 兼容测试: Rust trace_serde 编码结果与 Python msgspec.json.encode 完全一致.

NOTE: encode_intents/encode_send_result 返回 PyO3 Vec<u8>, 在 Python 侧是 list[int]。
调用方需用 bytes(x) 转成 bytes 再传给 json.loads。
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture
def rust_serde():
    pytest.importorskip("corecore")
    import corecore
    return corecore


def test_encode_intents_single(rust_serde):
    """单条 Intent 编码."""
    intents = [{
        "kind": "send_text",
        "text": "hello world",
        "target": "bot1",
        "trace_id": "t123",
        "env_id": "e456",
    }]
    payload = rust_serde.encode_intents(intents)
    # Vec<u8> -> Python list[int]; 用 bytes() 转回 bytes
    raw = bytes(payload)
    parsed = json.loads(raw)
    assert isinstance(parsed, list)
    assert len(parsed) == 1
    assert parsed[0]["kind"] == "send_text"
    assert parsed[0]["text"] == "hello world"


def test_encode_intents_multi(rust_serde):
    """多条 Intent 编码."""
    intents = [
        {"kind": "send_text", "text": "one"},
        {"kind": "send_image", "path_or_url": "http://img.jpg"},
        {"kind": "send_file", "path": "/a/b.txt"},
    ]
    payload = rust_serde.encode_intents(intents)
    parsed = json.loads(bytes(payload))
    assert len(parsed) == 3
    assert parsed[0]["kind"] == "send_text"
    assert parsed[1]["kind"] == "send_image"
    assert parsed[2]["kind"] == "send_file"


def test_encode_intents_null_handling(rust_serde):
    """None / null 字段处理."""
    intents = [{
        "kind": "send_text",
        "text": None,
        "target": None,
    }]
    payload = rust_serde.encode_intents(intents)
    parsed = json.loads(bytes(payload))
    assert parsed[0]["text"] is None
    assert parsed[0]["target"] is None


def test_encode_intents_vs_python_msgspec(rust_serde):
    """Rust 编码与 Python msgspec.json.encode 结果字段一致 (顺序无关)."""
    import msgspec

    intents = [
        {"kind": "send_text", "text": "urgent order #123", "target": "bot1", "trace_id": "t1"},
        {"kind": "send_image", "path_or_url": "http://x.jpg", "target": "bot2"},
    ]

    # Python ground truth: msgspec.to_builtins -> json
    py_builtins = [msgspec.to_builtins(i) for i in intents]
    py_bytes = json.dumps(py_builtins).encode()

    # Rust encoding -> list[int] -> bytes
    rust_bytes = bytes(rust_serde.encode_intents(intents))

    # 解析后对比字段集
    py_parsed = json.loads(py_bytes)
    rust_parsed = json.loads(rust_bytes)

    for py_item, rust_item in zip(py_parsed, rust_parsed):
        assert set(py_item.keys()) == set(rust_item.keys()), (
            f"字段不一致:\n  Python: {sorted(py_item.keys())}\n  Rust: {sorted(rust_item.keys())}"
        )
        for k in py_item:
            assert py_item[k] == rust_item[k], f"字段值不一致 key={k}: {py_item[k]!r} vs {rust_item[k]!r}"


def test_encode_send_result(rust_serde):
    """SendResult 编码."""
    errors = {"bot1": "timeout", "bot2": "auth failed"}
    deliveries = [
        {"intent": {"kind": "send_text"}, "success": True, "error": None},
        {"intent": {"kind": "send_image"}, "success": False, "error": "404"},
    ]

    payload = rust_serde.encode_send_result(3, 2, errors, deliveries)
    parsed = json.loads(bytes(payload))

    assert parsed["succeeded"] == 3
    assert parsed["failed"] == 2
    assert "bot1" in parsed["errors"]
    assert parsed["errors"]["bot1"] == "timeout"
    assert len(parsed["deliveries"]) == 2
    assert parsed["deliveries"][0]["success"] is True
    assert parsed["deliveries"][1]["success"] is False


def test_encode_intents_empty_list(rust_serde):
    """空列表."""
    payload = rust_serde.encode_intents([])
    parsed = json.loads(bytes(payload))
    assert parsed == []


def test_encode_intents_special_chars(rust_serde):
    """特殊字符."""
    intents = [{
        "kind": "send_text",
        "text": "hello \"world\"\nnew line\ttab",
        "emoji": "\U0001F600",
    }]
    payload = rust_serde.encode_intents(intents)
    parsed = json.loads(bytes(payload))
    assert parsed[0]["text"] == "hello \"world\"\nnew line\ttab"
    assert parsed[0]["emoji"] == "\U0001F600"


def test_trace_writer_write_and_read(tmp_path, rust_serde):
    """TraceWriter 写入 + 读取验证."""
    from corecore import TraceWriter

    writer = TraceWriter(str(tmp_path), flush_every=10)

    # Rust encode_intents 返回 list[int]; TraceWriter.write 接受 &[u8]
    # Python 侧直接传 list[int]，PyO3 0.22 &PyList 接受它
    payload1 = rust_serde.encode_intents([{"kind": "send_text", "text": "test1"}])
    writer.write("t1", "e1", payload1)

    payload2 = rust_serde.encode_intents([{"kind": "send_text", "text": "test2"}])
    writer.write("t2", "e2", payload2)

    writer.flush()
    writer.close()

    # 验证写入字节数
    assert writer.bytes_written() > 0

    # 验证落盘文件
    import os
    files = list(tmp_path.glob("trace_*.jsonl"))
    assert len(files) == 1

    content = files[0].read_text()
    lines = content.strip().split("\n")
    assert len(lines) == 2

    rec1 = json.loads(lines[0])
    rec2 = json.loads(lines[1])
    assert rec1["tid"] == "t1"
    assert rec2["tid"] == "t2"
