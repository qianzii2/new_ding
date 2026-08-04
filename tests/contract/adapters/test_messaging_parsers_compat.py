# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P1-B 兼容测试: Rust DingtalkMessageParser / ErpMessageParser 与 Python 解析结果对比."""

from __future__ import annotations

import json

import pytest


# ----- Python ground truth parsers -----


def _python_parse_dingtalk(raw: dict) -> dict:
    """Python 钉钉解析 (ground truth)."""
    msgtype = raw.get("msgtype", "")
    text_obj = raw.get("text") or {}
    text = (text_obj.get("content") or "").strip() if isinstance(text_obj, dict) else ""
    sender_id = raw.get("senderId") or raw.get("staffId")
    sender_name = raw.get("senderNick")
    source_msg_id = raw.get("messageId") or raw.get("msgId")
    return {
        "type": f"dingtalk.{msgtype}",
        "msg_kind": msgtype or "text",
        "text": text,
        "sender_id": sender_id,
        "sender_name": sender_name,
        "source_msg_id": source_msg_id,
    }


def _python_parse_erp(data: dict) -> dict:
    """Python ERP 解析 (ground truth)."""
    msg_type = data.get("type", "") or data.get("event", "")
    text = ""
    for key in ["content", "message", "text"]:
        if key in data:
            t = str(data[key]).strip()
            if t:
                text = t
                break
    sender = data.get("from") or data.get("sender") or data.get("userId")
    sender_name = data.get("fromName") or data.get("senderName") or data.get("userName")
    source_id = data.get("id") or data.get("msgId") or data.get("messageId")
    return {
        "type": f"erp.{msg_type}" if msg_type else "erp.unknown",
        "text": text,
        "sender_id": sender,
        "sender_name": sender_name,
        "source_msg_id": source_id,
    }


@pytest.fixture
def dingtalk_parser():
    pytest.importorskip("corecore")
    from corecore import DingtalkMessageParser
    return DingtalkMessageParser()


@pytest.fixture
def erp_parser():
    pytest.importorskip("corecore")
    from corecore import ErpMessageParser
    return ErpMessageParser()


# ----- Dingtalk tests -----


def test_dingtalk_basic_text(dingtalk_parser):
    """基本文本消息."""
    raw = {
        "msgtype": "text",
        "text": {"content": "hello world"},
        "senderId": "uid123",
        "senderNick": "Alice",
        "messageId": "msg001",
    }
    parsed = dingtalk_parser.parse_dict(raw)
    assert parsed.type_ == "dingtalk.text"
    assert parsed.msg_kind == "text"
    assert parsed.text == "hello world"
    assert parsed.sender_id == "uid123"
    assert parsed.sender_name == "Alice"
    assert parsed.source_msg_id == "msg001"

    # 与 Python ground truth 对比
    py = _python_parse_dingtalk(raw)
    assert parsed.type_ == py["type"]
    assert parsed.text == py["text"]
    assert parsed.sender_id == py["sender_id"]


def test_dingtalk_markdown(dingtalk_parser):
    """Markdown 消息."""
    raw = {
        "msgtype": "markdown",
        "text": {"content": "## Title\n\nContent"},
        "senderId": "uid456",
        "senderNick": "Bob",
    }
    parsed = dingtalk_parser.parse_dict(raw)
    assert parsed.type_ == "dingtalk.markdown"
    assert parsed.msg_kind == "markdown"
    assert "Title" in parsed.text


def test_dingtalk_missing_fields(dingtalk_parser):
    """字段缺失情况."""
    raw = {"msgtype": "text"}
    parsed = dingtalk_parser.parse_dict(raw)
    assert parsed.type_ == "dingtalk.text"
    assert parsed.text == ""
    assert parsed.sender_id is None


def test_dingtalk_image(dingtalk_parser):
    """图片消息."""
    raw = {
        "msgtype": "image",
        "image": {"mediaId": "media123"},
        "senderId": "uid789",
    }
    parsed = dingtalk_parser.parse_dict(raw)
    assert parsed.type_ == "dingtalk.image"
    assert parsed.msg_kind == "image"


def test_dingtalk_json_text(dingtalk_parser):
    """JSON 文本解析 (备用路径)."""
    json_str = json.dumps({
        "msgtype": "text",
        "text": {"content": "hello"},
        "senderId": "u1",
    })
    parsed = dingtalk_parser.parse(json_str)
    assert parsed.type_ == "dingtalk.text"
    assert parsed.text == "hello"


def test_dingtalk_vs_python_random(dingtalk_parser):
    """随机生成 100 条钉钉消息, 与 Python ground truth 逐一对比."""
    import random
    rng = random.Random(77777)

    msgtypes = ["text", "markdown", "image", "file", "audio"]
    texts = ["hello", "urgent order #123", "", "confirm #456"]

    for trial in range(100):
        raw = {
            "msgtype": rng.choice(msgtypes),
            "text": {"content": rng.choice(texts)},
        }
        if rng.random() < 0.7:
            raw["senderId"] = f"uid{rng.randint(1,999)}"
        if rng.random() < 0.5:
            raw["senderNick"] = f"User{rng.randint(1,999)}"
        if rng.random() < 0.5:
            raw["messageId"] = f"msg{rng.randint(1,999)}"

        parsed = dingtalk_parser.parse_dict(raw)
        py = _python_parse_dingtalk(raw)

        assert parsed.type_ == py["type"], f"trial={trial}: type mismatch"
        assert parsed.text == py["text"], f"trial={trial}: text mismatch"
        assert parsed.sender_id == py["sender_id"], f"trial={trial}: sender_id mismatch"


# ----- ERP tests -----


def test_erp_basic(erp_parser):
    """基本 ERP 消息."""
    raw = {
        "type": "order",
        "content": "order #12345 created",
        "from": "erp_sys",
        "id": "evt001",
    }
    parsed = erp_parser.parse_dict(raw)
    assert parsed.type_ == "erp.order"
    assert parsed.msg_kind == "erp"
    assert parsed.text == "order #12345 created"
    assert parsed.sender_id == "erp_sys"
    assert parsed.source_msg_id == "evt001"


def test_erp_event(erp_parser):
    """ERP event 类型."""
    raw = {
        "event": "user.login",
        "message": "user Alice logged in",
        "from": "auth_svc",
        "id": "evt002",
    }
    parsed = erp_parser.parse_dict(raw)
    assert "user.login" in parsed.type_
    assert parsed.text == "user Alice logged in"


def test_erp_missing_fields(erp_parser):
    """ERP 字段缺失."""
    raw = {"type": "unknown"}
    parsed = erp_parser.parse_dict(raw)
    assert "unknown" in parsed.type_
    assert parsed.text == ""
    assert parsed.sender_id is None


def test_erp_json_text(erp_parser):
    """ERP JSON 文本解析."""
    json_str = json.dumps({
        "type": "order",
        "content": "order #789 created",
        "from": "erp_sys",
    })
    parsed = erp_parser.parse(json_str)
    assert parsed.type_ == "erp.order"
    assert parsed.text == "order #789 created"


def test_erp_vs_python_random(erp_parser):
    """随机生成 100 条 ERP 消息, 与 Python ground truth 逐一对比."""
    import random
    rng = random.Random(88888)

    types = ["order", "user", "billing", "inventory", ""]
    content_keys = ["content", "message", "text"]
    senders = ["erp_sys", "auth_svc", "billing_svc", ""]

    for trial in range(100):
        raw = {}
        if rng.random() < 0.8:
            raw["type"] = rng.choice(types)
        if rng.random() < 0.8:
            key = rng.choice(content_keys)
            raw[key] = rng.choice(["order #123", "user logged in", "payment received", "item updated", ""])
        if rng.random() < 0.7:
            raw["from"] = rng.choice(senders)
        if rng.random() < 0.5:
            raw["id"] = f"evt{rng.randint(1,999)}"

        parsed = erp_parser.parse_dict(raw)
        py = _python_parse_erp(raw)

        assert parsed.type_ == py["type"], f"trial={trial}: type mismatch raw={raw}"
        assert parsed.text == py["text"], f"trial={trial}: text mismatch raw={raw}"
        assert parsed.sender_id == py["sender_id"], f"trial={trial}: sender_id mismatch raw={raw}"
