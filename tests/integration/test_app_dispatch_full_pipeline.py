# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App.dispatch 完整链路闭环集成测试.

覆盖: StubSource -> Envelope -> HandlerGroup -> Intent -> apply_intents -> _FakePeer
完整管道,验证 end-to-end 语义。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler
from corepkg.runtime.source import StubSource
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_true,
)

pytestmark = pytest.mark.integration


class _FakePeer:
    def __init__(self, name: str = "test") -> None:
        self.name = name
        self.sent: list[str] = []

    async def send_text(self, content: str, **kw: Any) -> bool:
        self.sent.append(content)
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        return True

    async def stop(self) -> None:
        pass


def _env(text: str = "hello", source_name: str = "test_bot") -> Envelope:
    return Envelope(
        type="test.event",
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name=source_name),
    )


# ---------------------------------------------------------------------------
# 核心: App.dispatch 全链路
# ---------------------------------------------------------------------------


class TestAppDispatchFullPipeline:
    @staticmethod
    @pytest.mark.asyncio
    async def test_source_to_peer_full_pipeline() -> None:
        """StubSource -> dispatch -> handler -> apply_intents -> _FakePeer."""
        app = App()
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(rules=[KeywordRule("hi")], send_to=[Target(kind="bot", name="default")])
        async def hi_handler(env: Envelope, send: Any) -> None:
            await send.text("hello back")

        app.register_handler(hi_handler)
        await app.start()
        try:
            env = _env(text="hi", source_name="other")
            await app.dispatch(env)
            await asyncio.sleep(0.02)
            expect_equal(len(peer.sent), 1, "peer 应收到 1 条消息")
            expect_equal(peer.sent[0], "hello back", 'peer.sent[0] == "hello back"')
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_handler_returns_intent() -> None:
        """Handler return Intent 路径也走全链路."""
        from corepkg.contracts.intent import send_text

        app = App()
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(
            rules=[KeywordRule("return-intent")],
            send_to=[Target(kind="bot", name="default")],
        )
        async def ret_handler(env: Envelope, send: Any) -> list[Any]:
            await asyncio.sleep(0)
            return [send_text("returned", target=Target(kind="bot", name="default"))]

        app.register_handler(ret_handler)
        await app.start()
        try:
            env = _env(text="return-intent", source_name="other")
            await app.dispatch(env)
            await asyncio.sleep(0.02)
            expect_equal(len(peer.sent), 1, "return Intent 路径 peer 应收到 1 条")
            expect_equal(peer.sent[0], "returned", 'peer.sent[0] == "returned"')
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_multiple_handlers_blocking() -> None:
        """block=True handler 命中后不再执行后续 handler."""
        order: list[str] = []

        app = App()
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(
            rules=[KeywordRule("multi")],
            name="first",
            priority=10,
            block=True,
            send_to=[Target(kind="bot", name="default")],
        )
        async def first(env: Envelope, send: Any) -> list[Any]:
            await asyncio.sleep(0)
            order.append("first")
            from corepkg.contracts.intent import send_text as _send_text

            return [_send_text("blocked", target=Target(kind="bot", name="default"))]

        @handler(rules=[KeywordRule("multi")], name="second", priority=20, block=False)
        async def second(env: Envelope, send: Any) -> None:
            await asyncio.sleep(0)
            order.append("second")

        app.register_handler(first)
        app.register_handler(second)
        await app.start()
        try:
            env = _env(text="multi", source_name="other")
            await app.dispatch(env)
            await asyncio.sleep(0.02)
            expect_equal(order, ["first"], "block handler 命中后应停止")
            expect_equal(len(peer.sent), 1, "仅 first handler 发送了消息")
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_no_handler_matched_no_send() -> None:
        """无 handler 匹配时 peer 不发送任何消息."""
        app = App()
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(rules=[KeywordRule("specific")], send_to=[Target(kind="bot", name="default")])
        async def specific(env: Envelope, send: Any) -> None:
            await send.text("specific")

        app.register_handler(specific)
        await app.start()
        try:
            env = _env(text="unmatched", source_name="other")
            await app.dispatch(env)
            await asyncio.sleep(0.02)
            expect_equal(len(peer.sent), 0, "无匹配时 peer 不应发送消息")
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_idempotency_skips_duplicate() -> None:
        """幂等键重复时 dispatch 跳过."""
        app = App(use_idempotency=True)
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(rules=[KeywordRule("idemp")], send_to=[Target(kind="bot", name="default")])
        async def idemp_handler(env: Envelope, send: Any) -> None:
            await send.text("once")

        app.register_handler(idemp_handler)
        await app.start()
        try:
            env = _env(text="idemp", source_name="other")
            await app.dispatch(env)
            await asyncio.sleep(0.02)
            await app.dispatch(env)  # 重复
            await asyncio.sleep(0.02)
            expect_equal(len(peer.sent), 1, "重复消息应被幂等跳过,只发 1 次")
        finally:
            await app.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_hop_limit_rejected() -> None:
        """hop_count >= hop_limit 时 dispatch 拒绝."""
        app = App(hop_limit=3)
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(rules=[KeywordRule("hop")], send_to=[Target(kind="bot", name="default")])
        async def hop_handler(env: Envelope, send: Any) -> None:
            await send.text("hop")

        app.register_handler(hop_handler)
        await app.start()
        try:
            env = _env(text="hop", source_name="other").with_hop(3)
            await app.dispatch(env)
            await asyncio.sleep(0.02)
            expect_equal(len(peer.sent), 0, "hop 超限应拒绝 dispatch")
        finally:
            await app.stop()


# ---------------------------------------------------------------------------
# StubSource -> App 真实集成
# ---------------------------------------------------------------------------


class TestStubSourceIntegration:
    @staticmethod
    @pytest.mark.asyncio
    async def test_stub_source_triggers_dispatch() -> None:
        """StubSource.enqueue -> dispatch -> handler 真实触发."""
        app = App()
        peer = _FakePeer("default")
        app.register_peer(peer)

        @handler(rules=[KeywordRule("from-source")], send_to=[Target(kind="bot", name="default")])
        async def src_handler(env: Envelope, send: Any) -> None:
            await send.text("from_source")

        app.register_handler(src_handler)
        source = StubSource(name="test_source")
        app.register_source(source)
        await app.start()
        try:
            source.enqueue(_env(text="from-source", source_name="src"))
            await asyncio.sleep(0.1)
            expect_equal(len(peer.sent), 1, "StubSource 触发 handler")
            expect_equal(peer.sent[0], "from_source", 'peer.sent[0] == "from_source"')
        finally:
            await app.stop()


# ---------------------------------------------------------------------------
# EventBus 事件集成
# ---------------------------------------------------------------------------


class TestEventBusIntegration:
    @staticmethod
    @pytest.mark.asyncio
    async def test_intent_raised_event_published() -> None:
        """IntentRaised 事件在 dispatch 过程中被正确发布."""
        from corepkg.runtime.events import IntentRaised

        app = App()
        peer = _FakePeer("default")
        app.register_peer(peer)
        raised_events: list[Any] = []

        app.bus.subscribe(IntentRaised, lambda e: raised_events.append(e))

        @handler(rules=[KeywordRule("event")], send_to=[Target(kind="bot", name="default")])
        async def ev_handler(env: Envelope, send: Any) -> None:
            await send.text("evented")

        app.register_handler(ev_handler)
        await app.start()
        try:
            env = _env(text="event", source_name="other")
            await app.dispatch(env)
            await asyncio.sleep(0.05)
            expect_true(len(raised_events) >= 1, "IntentRaised 事件应被发布")
        finally:
            await app.stop()


__all__ = [
    "TestAppDispatchFullPipeline",
    "TestEventBusIntegration",
    "TestStubSourceIntegration",
]
