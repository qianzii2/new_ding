# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""DingtalkStreamSource 测试：_build_envelope 构造逻辑 + 时间戳过滤.

覆盖应测项: B03, B04

测试策略:
- 纯逻辑测试，不启动真实 SDK 连接
- 正向断言：_build_envelope 从 raw dict 构造正确的 Envelope 字段
- 反向断言：不同类型消息的 text 提取、@机器人名去前缀、未知 msgtype → UNKNOWN
- 边界值：时间戳过期（>30s）消息被拒绝
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from adapters.messaging.dingtalk_stream import (
    _StreamAdapter,
    DingtalkStreamSource,
    _msg_kind,
)
from corepkg.contracts.envelope import MsgKind
from tests.conftest import assert_protocol_compliant


# ---- 契约验证: _StreamAdapter mock payload 必须满足最小接口 ----
class _MockPayloadProtocol:
    """SDK 消息 payload 的最小契约."""
    data: Any


# 验证 MagicMock 满足契约
_mock = MagicMock()
_mock.data = {"createAt": 0}
assert_protocol_compliant(_mock, _MockPayloadProtocol, label="MockPayload")


# ---- _build_envelope 测试 ----

class TestBuildEnvelope:
    """_build_envelope — 从钉钉 raw dict 构造 Envelope."""

    @staticmethod
    def _make_source() -> DingtalkStreamSource:
        return DingtalkStreamSource(
            name="test_bot",
            app_key="test_key",
            app_secret="test_sec",
        )

    def test_text_message(self) -> None:
        """普通文本消息构造正确."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "查询订单 12345"},
            "conversationId": "cid_abc",
            "conversationType": "2",
            "senderNick": "张三",
            "senderStaffId": "user123",
            "msgId": "msg_001",
            "sessionWebhook": "https://s.example.com/wh",
        }
        env = src._build_envelope(raw)
        assert env.type == "dingtalk.message"
        assert env.text == "查询订单 12345"
        assert env.msg_kind == MsgKind.TEXT
        assert env.sender_name == "张三"
        assert env.sender_id == "user123"
        assert env.conversation_id == "cid_abc"
        assert env.source_msg_id == "msg_001"
        # 反向断言: text 不是空字符串
        assert env.text != ""
        # reply_to 应包含 session+复合编码
        assert env.reply_to is not None
        assert env.reply_to.kind == "bot"
        assert env.reply_to.name == "test_bot"
        assert env.reply_to.window is not None
        assert "session:" in env.reply_to.window

    def test_at_prefix_removed(self) -> None:
        """群聊 @机器人名 前缀被去掉."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "@订单机器人 查询订单"},
            "conversationId": "cid_abc",
            "conversationType": "2",
            "senderNick": "张三",
            "senderStaffId": "user123",
            "msgId": "msg_001",
        }
        env = src._build_envelope(raw)
        assert env.text == "查询订单", "@前缀应被去掉"
        # 反向断言: @ 符号不在结果中
        assert "@" not in env.text

    def test_at_prefix_with_spaces(self) -> None:
        """@机器人名 后有多余空格也被去掉."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "@订单机器人   查询订单"},
            "conversationType": "2",
            "conversationId": "cid_abc",
            "senderNick": "张三",
            "senderStaffId": "user123",
            "msgId": "msg_001",
        }
        env = src._build_envelope(raw)
        assert env.text == "查询订单"

    def test_no_at_prefix(self) -> None:
        """无 @前缀时 text 原样保留."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "直接文本消息"},
            "conversationId": "cid_abc",
            "conversationType": "2",
            "senderNick": "张三",
            "senderStaffId": "user123",
            "msgId": "msg_001",
        }
        env = src._build_envelope(raw)
        assert env.text == "直接文本消息"

    def test_unknown_msgtype(self) -> None:
        """未知 msgtype → MsgKind.UNKNOWN."""
        src = self._make_source()
        raw = {
            "msgtype": "unknown_type_xyz",
            "conversationId": "cid_abc",
            "conversationType": "2",
        }
        env = src._build_envelope(raw)
        assert env.msg_kind == MsgKind.UNKNOWN
        # 反向断言: 不是 TEXT
        assert env.msg_kind != MsgKind.TEXT

    def test_empty_text_content(self) -> None:
        """text.content 为空时 text 为空字符串."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {},
            "conversationId": "cid_abc",
            "conversationType": "2",
        }
        env = src._build_envelope(raw)
        assert env.text == ""

    def test_private_chat_reply_to(self) -> None:
        """私聊 (conversationType=1) 的 reply_to 使用 p2p 前缀."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "hello"},
            "conversationId": "conv_private",
            "conversationType": "1",
            "senderNick": "张三",
            "senderStaffId": "user123",
            "msgId": "msg_001",
        }
        env = src._build_envelope(raw)
        assert env.reply_to is not None
        assert env.reply_to.window is not None
        assert "p2p:" in env.reply_to.window
        # 反向断言: 不是群聊前缀
        assert "cid:" not in env.reply_to.window

    def test_group_chat_no_session_reply_to(self) -> None:
        """群聊无 sessionWebhook 时 reply_to 使用 cid 前缀."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "hello"},
            "conversationId": "cid_group1",
            "conversationType": "2",
            "senderNick": "张三",
            "senderStaffId": "user123",
            "msgId": "msg_001",
        }
        env = src._build_envelope(raw)
        assert env.reply_to is not None
        assert env.reply_to.window is not None
        assert "cid:" in env.reply_to.window
        # 反向断言: 不是私聊前缀
        assert "p2p:" not in env.reply_to.window

    def test_trace_id_generated(self) -> None:
        """trace_id 自动生成且非空."""
        src = self._make_source()
        raw = {
            "msgtype": "text",
            "text": {"content": "hello"},
            "conversationId": "cid_abc",
            "conversationType": "2",
        }
        env = src._build_envelope(raw)
        assert len(env.trace_id) > 0
        assert len(env.id) > 0
        # 反向断言: trace_id 不是默认值 '-'
        assert env.trace_id != "-"


# ---- _msg_kind 测试 ----

class TestMsgKind:
    """_msg_kind 辅助函数."""

    def test_text(self) -> None:
        assert _msg_kind("text") == MsgKind.TEXT
        assert _msg_kind("text") != MsgKind.IMAGE

    def test_image(self) -> None:
        assert _msg_kind("image") == MsgKind.IMAGE
        assert _msg_kind("image") != MsgKind.TEXT

    def test_file(self) -> None:
        assert _msg_kind("file") == MsgKind.FILE
        assert _msg_kind("file") != MsgKind.TEXT

    def test_voice(self) -> None:
        assert _msg_kind("voice") == MsgKind.VOICE
        assert _msg_kind("voice") != MsgKind.TEXT

    def test_unknown(self) -> None:
        assert _msg_kind("garbage") == MsgKind.UNKNOWN
        assert _msg_kind("garbage") != MsgKind.TEXT


# ---- _StreamAdapter 时间戳过滤 ----

class Test_StreamAdapter:
    """_StreamAdapter.process() — 消息时间戳过滤."""

    @staticmethod
    def _make_payload(create_at: int, data: dict[str, Any] | None = None) -> Any:
        """构造模拟的 SDK 消息 payload."""
        payload = MagicMock()
        payload.data = {"createAt": create_at, **(data or {})}
        return payload

    @pytest.mark.asyncio
    async def test_recent_message_accepted(self) -> None:
        """最近的消息应被接受（ack_ok）."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        adapter = _StreamAdapter("bot1", queue)
        now_ts = int(time.time())
        payload = self._make_payload(now_ts * 1000)  # 毫秒级时间戳

        status, msg = await adapter.process(payload)
        assert status == 200
        assert msg == "OK"
        # 反向断言: 不是拒绝状态
        assert status != 500

    @pytest.mark.asyncio
    async def test_old_message_rejected(self) -> None:
        """>30s 前的消息应被拒绝."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        adapter = _StreamAdapter("bot1", queue)
        old_ts = int(time.time()) - 60  # 60 秒前
        payload = self._make_payload(old_ts)  # 秒级时间戳

        status, msg = await adapter.process(payload)
        assert status == 500  # 拒绝


__all__ = [
    "TestBuildEnvelope",
    "Test_StreamAdapter",
    "TestMsgKind",
]