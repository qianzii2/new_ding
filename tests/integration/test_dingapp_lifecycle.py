# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DingApp 全链路集成测试: 启动 → 消息处理 → 发送 → 停止.

覆盖应测项: B001-B009, E007, E011, F004, I001-I002, I006

测试策略:
- 使用 StubSource + StubPeer 替代真实钉钉 SDK
- 验证状态 (intents 产生、发送结果) 优于验证交互
- 每个测试独立，不依赖执行顺序
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.events import HandlerFailed
from corepkg.runtime.handler import handler
from corepkg.runtime.sender import Sender
from corepkg.runtime.source import StubSource
from ding_app import DingApp
from tests.conftest import _StubPeer

# asyncio.Event 等待：使用 _StubPeer.sent_event 替代固定 sleep，
# 消除非确定性因素，在慢机器上也不会 flaky。
_DISPATCH_TIMEOUT = 2.0


async def _wait_for_sent(peer: Any, timeout: float = _DISPATCH_TIMEOUT) -> None:
    """等待 peer 收到至少一条消息，超时抛 TimeoutError。调用后清除 event 以便复用。"""
    await asyncio.wait_for(peer.sent_event.wait(), timeout=timeout)
    peer.sent_event.clear()


async def _yield_control() -> None:
    """让出控制权给事件循环，轮询等待最多 2s。"""
    for _ in range(200):
        await asyncio.sleep(0.01)


# ---- 测试 handler ----

@handler(
    name="test_echo",
    rules=[KeywordRule("hello")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=10,
    block=True,
    allow_echo=True,
)
async def _test_echo_handler(env: Envelope, send: Sender) -> None:
    await send.text(f"echo: {env.text}")


@handler(
    name="test_nonblock",
    rules=[KeywordRule("hello")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=20,
    block=False,
    allow_echo=True,
)
async def _test_nonblock_handler(env: Envelope, send: Sender) -> None:
    await send.text("nonblock reply")


@handler(
    name="test_crash",
    rules=[KeywordRule("crash")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=1,
    block=False,
    allow_echo=True,
)
async def _test_crash_handler(env: Envelope, send: Sender) -> None:
    raise RuntimeError("intentional crash")


# ---- Fixtures ----

@pytest.fixture
def app_with_stub() -> DingApp:
    """DingApp 配置 StubPeer + StubSource."""
    app = DingApp(use_rate_limit=False)
    peer = _StubPeer(name="bot1", kind="bot")
    app.register_peer(peer)
    source = StubSource(name="stub")
    app.register_source(source)
    return app


# ---- 测试 ----

class TestDingAppLifecycle:
    """DingApp 启动/停止生命周期."""

    @pytest.mark.asyncio
    async def test_start_and_stop(self, app_with_stub: DingApp) -> None:
        """DingApp 启动后 sources 数量正确，停止后 sources 已停止."""
        app = app_with_stub
        app.register_handler(_test_echo_handler)

        # 手动启动 bus 和 sources（不进入 idle loop）
        await app.bus.start()
        for source in app.sources:
            await source.start(app._dispatch_one)

        assert len(app.sources) == 1
        assert len(app.handlers) == 1
        # 反向断言: 启动后 source 处于 running 状态
        assert app.sources[0]._running, "source 应处于 running 状态"

        # 停止
        await app.stop()
        # 反向断言: 停止后 source 不再 running
        assert not app.sources[0]._running, "source 应已停止"

    @pytest.mark.asyncio
    async def test_stop_calls_source_stop(self, app_with_stub: DingApp) -> None:
        """DingApp.stop() 调用 source.stop()，source 停止后不再 running."""
        app = app_with_stub
        app.register_handler(_test_echo_handler)

        await app.bus.start()
        for source in app.sources:
            await source.start(app._dispatch_one)

        src = app.sources[0]
        assert src._running, "source 应处于 running 状态"

        await app.stop()
        assert not src._running, "source 应已停止"
        # 反向断言: 停止后 bus 的 host_task 已清除
        assert app.bus._host_task is None, "bus host_task 应为 None"


class TestDingAppDispatch:
    """DingApp 消息 dispatch 全链路."""

    @pytest.mark.asyncio
    async def test_message_dispatched_to_handler(self, app_with_stub: DingApp) -> None:
        """消息到达 → handler 匹配 → 产生 Intent → 发送成功."""
        app = app_with_stub
        app.register_handler(_test_echo_handler)

        await app.bus.start()
        src: StubSource = app.sources[0]  # type: ignore[assignment]
        await src.start(app._dispatch_one)

        # 发送消息
        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="hello world",
            trace_id="trace-001",
        )
        src.enqueue(env)

        # 等待异步处理 — 使用 Event 替代固定 sleep
        peer = app.peers.get("bot1")
        await _wait_for_sent(peer)

        # 验证 peer 收到消息
        assert len(peer.sent) == 1, "peer 应收到恰好一条消息"
        assert peer.sent[0]["method"] == "send_text"

        await app.stop()

    @pytest.mark.asyncio
    async def test_handler_not_matched_no_intents(self, app_with_stub: DingApp) -> None:
        """不匹配的消息不产生 Intent."""
        app = app_with_stub
        app.register_handler(_test_echo_handler)  # 仅匹配 "hello"

        await app.bus.start()
        src: StubSource = app.sources[0]  # type: ignore[assignment]
        await src.start(app._dispatch_one)

        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="no match here",
            trace_id="trace-001",
        )
        src.enqueue(env)
        await _yield_control()

        peer = app.peers.get("bot1")
        assert len(peer.sent) == 0, "不匹配的消息不应产生发送"

        await app.stop()

    @pytest.mark.asyncio
    async def test_block_handler_stops_chain(self, app_with_stub: DingApp) -> None:
        """block=True 的 handler 阻止后续 handler 执行."""
        app = app_with_stub
        # block handler 先注册 (priority=10)
        app.register_handler(_test_echo_handler)
        # nonblock handler 后注册 (priority=20)
        app.register_handler(_test_nonblock_handler)

        await app.bus.start()
        src: StubSource = app.sources[0]  # type: ignore[assignment]
        await src.start(app._dispatch_one)

        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="hello world",
            trace_id="trace-001",
        )
        src.enqueue(env)
        peer = app.peers.get("bot1")
        await _wait_for_sent(peer)

        # echo handler 发送了 "echo: hello world"
        # nonblock handler 不应执行（被 block）
        sent_texts = [s["content"] for s in peer.sent]
        assert any("echo:" in t for t in sent_texts), "block handler 应执行"
        assert "nonblock reply" not in sent_texts, "nonblock handler 不应执行"

        await app.stop()

    @pytest.mark.asyncio
    async def test_handler_exception_publishes_event(self, app_with_stub: DingApp) -> None:
        """handler 异常时发布 HandlerFailed 事件."""
        app = app_with_stub
        app.register_handler(_test_crash_handler)

        await app.bus.start()
        src: StubSource = app.sources[0]  # type: ignore[assignment]
        await src.start(app._dispatch_one)

        received_events: list[Any] = []

        async def _on_failed(event: HandlerFailed) -> None:
            received_events.append(event)

        app.bus.subscribe(HandlerFailed, _on_failed)

        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="crash now",
            trace_id="trace-001",
        )
        src.enqueue(env)
        await _yield_control()

        assert len(received_events) == 1, "应发布恰好一个 HandlerFailed 事件"
        assert received_events[0].handler_name == "test_crash"

        await app.stop()

    @pytest.mark.asyncio
    async def test_hop_count_limit_drops_message(self, app_with_stub: DingApp) -> None:
        """hop_count 超限时消息被丢弃，不产生 Intent."""
        app = app_with_stub
        app.register_handler(_test_echo_handler)

        await app.bus.start()
        src: StubSource = app.sources[0]  # type: ignore[assignment]
        await src.start(app._dispatch_one)

        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="hello",
            trace_id="trace-001",
            hop_count=999,  # 远超 HOP_LIMIT=5
        )
        src.enqueue(env)
        await _yield_control()

        peer = app.peers.get("bot1")
        assert len(peer.sent) == 0, "hop_count 超限应丢弃消息"

        await app.stop()

    @pytest.mark.asyncio
    async def test_register_peer_sets_deps(self) -> None:
        """register_peer 设置 deps['bot'] 为最后一个注册的 peer."""
        app = DingApp(use_rate_limit=False)
        peer1 = _StubPeer(name="bot1", kind="bot")
        peer2 = _StubPeer(name="bot2", kind="bot")

        app.register_peer(peer1)
        app.register_peer(peer2)

        # deps["bot"] 应为最后一个注册的 peer
        assert app.deps["bot"] is peer2, "deps['bot'] 应为最后一个注册的 peer"
        # 反向断言: 不是第一个 peer
        assert app.deps["bot"] is not peer1


class TestDingAppGuard:
    """DingApp guard 限流检查."""

    @pytest.mark.asyncio
    async def test_guard_rejects_over_limit(self) -> None:
        """guard 拒绝时消息被丢弃."""
        app = DingApp(use_rate_limit=True, rate_limit_max_per_minute=1)
        peer = _StubPeer(name="bot1", kind="bot")
        app.register_peer(peer)
        source = StubSource(name="stub")
        app.register_source(source)
        app.register_handler(_test_echo_handler)

        await app.bus.start()
        src: StubSource = app.sources[0]  # type: ignore[assignment]
        await src.start(app._dispatch_one)

        # 第一条消息通过
        env1 = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="hello",
            trace_id="trace-001",
        )
        src.enqueue(env1)
        await _wait_for_sent(peer)

        # 第二条消息应被 guard 拒绝
        env2 = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="hello again",
            trace_id="trace-002",
        )
        src.enqueue(env2)
        await _yield_control()

        # 只有第一条产生了发送
        assert len(peer.sent) == 1, "guard 应拒绝第二条消息"

        await app.stop()