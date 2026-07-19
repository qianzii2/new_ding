"""App 容器 + dispatch + Stub 集成测试。"""

from __future__ import annotations

import asyncio

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from app import App, StubSource
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.runtime.handler import handler
from corepkg.runtime.peer import BotInstance, ErpInstance
from corepkg.contracts.rule import KeywordRule, RegexRule


def _bot(name: str = "test_bot") -> BotInstance:
    return BotInstance(
        name=name, app_key="k", app_secret="s", robot_code="r",
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


class TestAppRegister:
    def test_register_peer_dep_handler(self) -> None:
        app = App()
        bot = _bot()
        app.register_peer(bot)
        app.register_dep(x=42)
        assert app.peers.get("test_bot") is bot
        assert app.deps["x"] == 42

        @handler(rules=[KeywordRule("hi")])
        async def fn(env, send):
            pass

        spec = app.register_handler(fn)
        assert spec.name == "fn"
        assert len(app.handlers) == 1

    def test_register_source(self) -> None:
        app = App()
        src = StubSource("s")
        app.register_source(src)
        assert app.sources == [src]


class TestAppDispatch:
    async def test_dispatch_simple(self) -> None:
        seen: list[str] = []

        @handler(rules=[KeywordRule("hi")], name="echo")
        async def fn(env, send):
            seen.append(env.text)

        app = App()
        app.register_handler(fn)
        env = Envelope(
            type="t", text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="x"),
            msg_kind=MsgKind.TEXT,
        )
        await app.dispatch(env)
        assert seen == ["hi"]

    async def test_hop_limit(self) -> None:
        seen: list[Envelope] = []

        @handler(rules=[KeywordRule("hi")])
        async def fn(env, send):
            seen.append(env)

        app = App()
        app.register_handler(fn)
        env = Envelope(
            type="t", text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="x"),
            msg_kind=MsgKind.TEXT,
            hop_count=10,
        )
        await app.dispatch(env)
        assert seen == []  # 提前丢弃


class TestAppStartStop:
    async def test_start_stop_with_stub_source(self) -> None:
        app = App()
        src = StubSource("stub")
        sink = src.attach_sink()
        app.register_source(src)
        app.register_peer(_bot("dummy"))

        await app.start()
        try:
            env = Envelope(
                type="t", text="hi",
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
        assert True

    async def test_start_fail_propagates(self) -> None:
        class BadSource:
            name = "bad"

            async def start(self, dispatch):
                raise RuntimeError("nope")

            async def stop(self):
                pass

        app = App()
        app.register_source(BadSource())
        try:
            await app.start()
        except RuntimeError:
            pass
        else:
            raise AssertionError("expected RuntimeError")
        await app.stop()


class TestAppFullLoop:
    async def test_end_to_end_with_stub(self) -> None:
        """完整闭环:StubSource 入 Envelope → handler → Sender → StubSource sink 接收。"""

        sent: list[str] = []

        @handler(
            rules=[RegexRule(r"^/echo\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="echo",
        )
        async def fn(env, send):
            m = env.match
            assert m is not None
            content = m.group(1)
            sent.append(content)
            await send.text(content)

        app = App()
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)

        # 把 send 出去的 envelope 投递给 stub sink
        original_send_text = app.peers.get("test_bot").send_text

        async def fake_send_text(content, **kwargs):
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

        assert sent == ["hello"]
        assert len(sink.received) == 1
        assert sink.received[0].text == "hello"


class TestIntentDispatch:
    """D2 Intent 风格 handler 测试。"""

    async def test_handler_returns_intents(self) -> None:
        """handler return [SendText(...)] 也能正确派发。"""
        from corepkg.contracts.intent import SendText

        @handler(
            rules=[RegexRule(r"^/hello\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="hello_intent",
        )
        async def fn(env, send):
            m = env.match
            assert m is not None
            return [SendText(f"hi {m.group(1)}", target=Target(kind="bot", name="test_bot"))]

        app = App()
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)

        async def fake_send_text(content, **kwargs):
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

        assert len(sink.received) == 1
        assert sink.received[0].text == "hi alice"


class TestEventBusAndTrace:
    """D1 EventBus + D5 TraceStore 集成测试。"""

    async def test_intent_raised_event_published(self) -> None:
        """每次 dispatch 都会发布 IntentRaised 事件给订阅者。"""
        from corepkg.contracts.intent import SendText
        from app import IntentRaised

        received: list[IntentRaised] = []

        async def listener(event: IntentRaised) -> None:
            received.append(event)

        @handler(
            rules=[RegexRule(r"^/evt\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="evt",
        )
        async def fn(env, send):
            m = env.match
            assert m is not None
            return [SendText(m.group(1), target=Target(kind="bot", name="test_bot"))]

        app = App()
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)
        app.bus.subscribe(IntentRaised, listener)

        async def fake_send_text(content, **kwargs):
            outbound = Envelope(
                type="bot.send", text=content,
                source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
                reply_to=Target(kind="bot", name="test_bot"),
            )
            src.deliver_outbound(Target(kind="bot", name="test_bot"), outbound)
            return True
        app.peers.get("test_bot").send_text = fake_send_text  # type: ignore[assignment]

        await app.start()
        try:
            env = Envelope(
                type="dingtalk.message", text="/evt hello",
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
        assert len(received) >= 1
        assert received[0].intent.kind == "send_text"
        assert received[0].intent.payload["text"] == "hello"

    async def test_trace_persisted_to_disk(self, tmp_path) -> None:
        """TraceStore 把每次 dispatch 的 trace 写入 logs/traces/<date>/<tid>.<eid>.json。"""
        from corepkg.contracts.intent import SendText
        import json
        import os
        import time

        @handler(
            rules=[RegexRule(r"^/trace\s+(.+)$")],
            send_to=[Target(kind="bot", name="test_bot")],
            name="trace_test",
        )
        async def fn(env, send):
            m = env.match
            assert m is not None
            return [SendText(m.group(1), target=Target(kind="bot", name="test_bot"))]

        app = App(use_otel_trace=False)
        # 改 trace root 到 tmp_path
        from corepkg.crosscutting.trace_store import TraceStore
        app.trace_store = TraceStore(root=str(tmp_path))
        src = StubSource("test_bot")
        sink = src.attach_sink(Target(kind="bot", name="test_bot"))
        app.register_source(src)
        app.register_peer(_bot("test_bot"))
        app.register_handler(fn)

        async def fake_send_text(content, **kwargs):
            outbound = Envelope(
                type="bot.send", text=content,
                source=SourceRef(kind=SourceKind.INTERNAL, name="app"),
                reply_to=Target(kind="bot", name="test_bot"),
            )
            src.deliver_outbound(Target(kind="bot", name="test_bot"), outbound)
            return True
        app.peers.get("test_bot").send_text = fake_send_text  # type: ignore[assignment]

        await app.start()
        try:
            env = Envelope(
                type="dingtalk.message", text="/trace abc",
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
        assert date_dir.exists(), f"trace dir 未创建: {date_dir}"
        files = list(date_dir.glob("*.json"))
        assert len(files) == 1, f"应有一个 trace 文件,实际 {files}"
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["text"] == "/trace abc"
        assert data["env_type"] == "dingtalk.message"
        # intents 字段是 list[list[dict]] —— 每次 record 都加一个 dump list
        flat = [item for sublist in data["intents"] for item in sublist]
        assert any(i["kind"] == "send_text" for i in flat)
        assert data["actual_sends"][0]["succeeded"] >= 1