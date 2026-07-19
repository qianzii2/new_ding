"""DingtalkStreamSource 测试 - 用 Stub Client 注入。"""

from __future__ import annotations

import asyncio
from typing import Any

from adapters.messaging.dingtalk_stream import DingtalkStreamSource


class TestEnvelopeBuilding:
    def _build_source(self) -> DingtalkStreamSource:
        return DingtalkStreamSource(name="order_bot", app_key="k", app_secret="s")

    def test_build_text_envelope(self) -> None:
        src = self._build_source()
        # 直接调 _build_envelope,绕过真实 client 启动
        env = src._build_envelope({
            "msgtype": "text",
            "text": {"content": "hello"},
            "senderNick": "张三",
            "senderStaffId": "staff_123",
            "conversationId": "conv_1",
            "msgId": "msg_1",
        })
        assert env.text == "hello"
        assert env.source.name == "order_bot"
        assert env.sender_name == "张三"
        assert env.sender_id == "staff_123"
        assert env.conversation_id == "conv_1"

    def test_build_empty_text(self) -> None:
        src = self._build_source()
        env = src._build_envelope({"msgtype": "text", "text": None})
        assert env.text == ""

    def test_unknown_msgtype(self) -> None:
        src = self._build_source()
        env = src._build_envelope({"msgtype": "weird"})
        # 不抛,降级到 UNKNOWN
        assert env.text == ""


class TestCallbackAdapter:
    def test_payload_dispatch(self) -> None:
        import queue as queue_mod

        src = DingtalkStreamSource(name="bot1", app_key="k", app_secret="s")
        # 直接构造 adapter,模拟 SDK 调用
        loop = asyncio.new_event_loop()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        from adapters.messaging.dingtalk_stream import _CallbackAdapter
        adapter = _CallbackAdapter("bot1", loop, q, src._stop_event)

        class FakePayload:
            data = {"msgtype": "text", "text": {"content": "hello"}}

        code, msg = adapter.process(FakePayload())
        assert code == 200
        # 从 loop 线程安全投到 q
        # 注:loop.call_soon_threadsafe 在没有 running loop 时会失败
        # 这里我们直接验证返回码,不在多线程跑

    def test_stop_event_short_circuit(self) -> None:
        import threading
        from adapters.messaging.dingtalk_stream import _CallbackAdapter

        stop = threading.Event()
        stop.set()
        adapter = _CallbackAdapter("bot1", None, None, stop)

        class FakePayload:
            data = {"msgtype": "text"}

        code, msg = adapter.process(FakePayload())
        assert code == 500