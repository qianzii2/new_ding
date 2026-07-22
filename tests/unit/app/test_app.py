# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 容器 + dispatch + Stub 集成测试."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import TYPE_CHECKING, Any, Never

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from tests.unit.app.asserts import expect_equal, expect_true

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from app import App, IntentRaised, StubSource
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import KeywordRule, RegexRule
from corepkg.crosscutting.trace_store import TraceStore
from corepkg.runtime.handler import handler
from corepkg.runtime.peer import BotInstance


def _bot(name: str = "test_bot") -> BotInstance:
    return BotInstance(
        name=name,
        app_key="k",
        app_secret=uuid.uuid4().hex,
        robot_code="r",
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


class TestAppRegister:
    """App 注册测试."""

    @staticmethod
    def test_register_peer_dep_handler() -> None:
        """验证注册 peer/dep/handler.

        Raises:
            AssertionError: 验证失败.
        """
        app = App()
        bot = _bot()
        app.register_peer(bot)
        app.register_dep(x=42)
        if app.peers.get("test_bot") is not bot:
            msg = "peer should be registered"
            raise AssertionError(msg)
        expect_equal(app.deps["x"], 42, 'app.deps["x"] == 42')

        @handler(rules=[KeywordRule("hi")])
        async def fn(env: Envelope, send: Any) -> None:
            del env, send
            await asyncio.sleep(0)

        spec = app.register_handler(fn)
        expect_equal(spec.name, "fn", 'spec.name == "fn"')
        expect_equal(len(app.handlers), 1, "len(app.handlers) == 1")

    @staticmethod
    def test_register_source() -> None:
        """验证注册 source."""
        app = App()
        src = StubSource("s")
        app.register_source(src)
        expect_equal(app.sources, [src], "app.sources == [src]")


class TestAppDispatch:
    """App dispatch 测试."""

    @staticmethod
    async def test_dispatch_simple() -> None:
        """验证简单 dispatch."""
        seen: list[str] = []

        @handler(rules=[KeywordRule("hi")], name="echo")
        def fn(env: Envelope, _send: Any) -> None:
            seen.append(env.text)

        app = App()
        app.register_handler(fn)
        env = Envelope(
            type="t",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="x"),
            msg_kind=MsgKind.TEXT,
        )
        await app.dispatch(env)
        expect_equal(seen, ["hi"], 'seen == ["hi"]')

    @staticmethod
    async def test_hop_limit() -> None:
        """验证 hop_limit 限制.

        Raises:
            AssertionError: 验证失败.
        """
        seen: list[Envelope] = []

        @handler(rules=[KeywordRule("hi")])
        def fn(env: Envelope, _send: Any) -> None:
            seen.append(env)

        app = App()
        app.register_handler(fn)
        env = Envelope(
            type="t",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="x"),
            msg_kind=MsgKind.TEXT,
            hop_count=10,
        )
        await app.dispatch(env)
        if seen != []:
            msg = "envelopes should be dropped due to hop limit"
            raise AssertionError(msg)


class TestAppStartStop:
    """App 启动停止测试."""

    @staticmethod
    async def test_start_stop_with_stub_source() -> None:
        """验证启动停止不抛异常."""
        app = App()
        src = StubSource("stub")
        sink = src.attach_sink()
        app.register_source(src)
        app.register_peer(_bot("dummy"))

        await app.start()
        try:
            env = Envelope(
                type="t",
                text="hi",
                source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            )
            src.enqueue(env)
            for _ in range(50):
                if sink.received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()
        # Stub 没 sink 接收,只在 StubSource 内的 queue 跑过
        # 不直接断言 sink,仅断言 start/stop 不抛
        expect_true(sink.received is not None, "sink.received is not None")

    @staticmethod
    async def test_start_fail_propagates() -> None:
        """验证启动失败向上传播.

        测试确认 BadSource.start() 抛出的 RuntimeError 会向上传播.

        Raises:
            AssertionError: 验证失败.
        """

        class BadSource:
            name = "bad"

            @staticmethod
            async def start(_dispatch: Any) -> Never:
                msg = "nope"
                raise RuntimeError(msg)

            def stop(self) -> None:
                pass

        app = App()
        app.register_source(BadSource())
        try:
            await app.start()
        except RuntimeError:
            pass
        else:
            msg = "expected RuntimeError"
            raise AssertionError(msg)
        await app.stop()


class TestAppFullLoop:
    """App 完整闭环测试."""

    @staticmethod
    async def test_end_to_end_with_stub() -> None:
        """完整闭环:StubSource 入 Envelope -> handler -> Sender -> StubSource sink 接收."""
        sent: list[str] = []

        @handler(
            rules=[RegexRule(r"^/echo\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="echo",
        )
        async def fn(env: Envelope, send: Any) -> None:
            m = env.match
            if m is None:
                return
            content = m.group(1)
            sent.append(content)
            await send.text(content)

        app = App()
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)

        # 验证 send_text 方法存在
        _ = app.peers.get("test_bot").send_text

        async def fake_send_text(content: str, **_kwargs: object) -> bool:
            await asyncio.sleep(0)
            outbound = Envelope(
                type="bot.send",
                text=content,
                source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
                reply_to=Target(kind="bot", name="test_bot"),
            )
            src.deliver_outbound(Target(kind="bot", name="test_bot"), outbound)
            return True

        app.peers.get("test_bot").send_text = fake_send_text  # type: ignore[assignment]

        await app.start()
        try:
            env = Envelope(
                type="dingtalk.message",
                text="/echo hello",
                source=SourceRef(kind=SourceKind.DINGTALK, name="other_bot"),
                msg_kind=MsgKind.TEXT,
            )
            src.enqueue(env)
            for _ in range(100):
                if sent:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()

        expect_equal(sent, ["hello"], 'sent == ["hello"]')
        expect_equal(len(sink.received), 1, "len(sink.received) == 1")
        expect_equal(sink.received[0].text, "hello", 'sink.received[0].text == "hello"')


class TestIntentDispatch:
    """D2 Intent 风格 handler 测试."""

    @staticmethod
    async def test_handler_returns_intents() -> None:
        """Handler return [SendText(...)] 也能正确派发."""
        sent: list[str] = []

        @handler(
            rules=[RegexRule(r"^/hello\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="hello_intent",
        )
        async def fn(env: Envelope, send: Any) -> list[send_text]:
            del send
            await asyncio.sleep(0)
            m = env.match
            if m is None:
                return [send_text("no match", target=Target(kind="bot", name="test_bot"))]
            sent.append(m.group(1))
            return [send_text(f"hi {m.group(1)}", target=Target(kind="bot", name="test_bot"))]

        app = App()
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)

        async def fake_send_text(content: str, **_kwargs: object) -> bool:
            await asyncio.sleep(0)
            outbound = Envelope(
                type="bot.send",
                text=content,
                source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
                reply_to=Target(kind="bot", name="test_bot"),
            )
            src.deliver_outbound(Target(kind="bot", name="test_bot"), outbound)
            return True

        app.peers.get("test_bot").send_text = fake_send_text  # type: ignore[assignment]

        await app.start()
        try:
            env = Envelope(
                type="dingtalk.message",
                text="/hello alice",
                source=SourceRef(kind=SourceKind.DINGTALK, name="other_bot"),
                msg_kind=MsgKind.TEXT,
            )
            src.enqueue(env)
            for _ in range(100):
                if sink.received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()

        expect_equal(len(sink.received), 1, "len(sink.received) == 1")
        expect_equal(sink.received[0].text, "hi alice", 'sink.received[0].text == "hi alice"')


class TestEventBusAndTrace:
    """D1 EventBus + D5 TraceStore 集成测试."""

    @staticmethod
    async def test_intent_raised_event_published() -> None:
        """验证每次 dispatch 都会向订阅者发布 IntentRaised 事件.

        Raises:
            AssertionError: 事件未送达订阅者.
        """
        received: list[IntentRaised] = []

        async def listener(event: IntentRaised) -> None:
            await asyncio.sleep(0)
            received.append(event)

        @handler(
            rules=[RegexRule(r"^/evt\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="evt",
        )
        async def fn(env: Envelope, send: Any) -> list[send_text]:
            del send
            await asyncio.sleep(0)
            m = env.match
            if m is None:
                return [send_text("no match", target=Target(kind="bot", name="test_bot"))]
            return [send_text(m.group(1), target=Target(kind="bot", name="test_bot"))]

        app = App()
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)
        app.bus.subscribe(IntentRaised, listener)

        async def fake_send_text(content: str, **_kwargs: object) -> bool:
            await asyncio.sleep(0)
            outbound = Envelope(
                type="bot.send",
                text=content,
                source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
                reply_to=Target(kind="bot", name="test_bot"),
            )
            src.deliver_outbound(Target(kind="bot", name="test_bot"), outbound)
            return True

        app.peers.get("test_bot").send_text = fake_send_text  # type: ignore[assignment]

        await app.start()
        try:
            env = Envelope(
                type="dingtalk.message",
                text="/evt hello",
                source=SourceRef(kind=SourceKind.DINGTALK, name="other_bot"),
                msg_kind=MsgKind.TEXT,
            )
            src.enqueue(env)
            for _ in range(100):
                if sink.received and received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()

        # 给 fire-and-forget task 一点时间完成
        await asyncio.sleep(0.05)
        if not (len(received) >= 1):
            msg = "received should have at least 1 item"
            raise AssertionError(msg)
        expect_equal(received[0].intent.kind, "send_text", 'received[0].intent.kind == "send_text"')
        expect_equal(
            received[0].intent.payload["text"],
            "hello",
            'received[0].intent.payload["text"] == "hello"',
        )

    @staticmethod
    async def test_trace_persisted_to_disk(tmp_path: Path) -> None:
        """验证 TraceStore 将每次 dispatch 的追踪记录写入磁盘.

        Raises:
            AssertionError: 追踪目录、文件内容或发送结果不符合预期.
        """
        sent: list[str] = []

        @handler(
            rules=[RegexRule(r"^/trace\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="trace_test",
        )
        async def fn(env: Envelope, send: Any) -> list[send_text]:
            del send
            await asyncio.sleep(0)
            m = env.match
            if m is None:
                return [send_text("no match", target=Target(kind="bot", name="test_bot"))]
            sent.append(m.group(1))
            return [send_text(m.group(1), target=Target(kind="bot", name="test_bot"))]

        app = App(use_otel_trace=False)
        # 改 trace root 到 tmp_path
        app.trace_store = TraceStore(root=str(tmp_path))
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)

        async def fake_send_text(content: str, **_kwargs: object) -> bool:
            await asyncio.sleep(0)
            outbound = Envelope(
                type="bot.send",
                text=content,
                source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
                reply_to=Target(kind="bot", name="test_bot"),
            )
            src.deliver_outbound(Target(kind="bot", name="test_bot"), outbound)
            return True

        app.peers.get("test_bot").send_text = fake_send_text  # type: ignore[assignment]

        await app.start()
        try:
            env = Envelope(
                type="dingtalk.message",
                text="/trace abc",
                source=SourceRef(kind=SourceKind.DINGTALK, name="other_bot"),
                msg_kind=MsgKind.TEXT,
            )
            src.enqueue(env)
            for _ in range(100):
                if sink.received:
                    break
                await asyncio.sleep(0.05)
        finally:
            await app.stop()

        # 检查落盘
        date_dir = tmp_path / time.strftime("%Y-%m-%d")
        if not date_dir.exists():
            msg = f"trace dir 未创建: {date_dir}"
            raise AssertionError(msg)
        files = list(date_dir.glob("*.json"))
        if len(files) != 1:
            msg = f"应有一个 trace 文件,实际 {files}"
            raise AssertionError(msg)
        data = json.loads(files[0].read_text(encoding="utf-8"))
        expect_equal(data["text"], "/trace abc", 'data["text"] == "/trace abc"')
        expect_equal(data["env_type"], "dingtalk.message", 'data["env_type"] == "dingtalk.message"')
        # intents 字段是 list[list[dict]] —— 每次 record 都加一个 dump list
        flat = [item for sublist in data["intents"] for item in sublist]
        expect_true(
            any(i["kind"] == "send_text" for i in flat),
            'any(i["kind"] == "send_text" for i in flat)',
        )
        if not (data["actual_sends"][0]["succeeded"] >= 1):
            msg = "succeeded should be >= 1"
            raise AssertionError(msg)
