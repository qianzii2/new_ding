# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PeerRegistry / Container / App 内部 helper 契约测试.

观察到的潜在 bug:

1. ``PeerRegistry.register`` 重复注册同名 peer 抛 ``ValueError("peer 'x' 已注册")`` —
   但没有 unregister / replace API, 没办法"覆盖"或"重置". 期望: 至少
   文档化"如要替换, 重建 PeerRegistry" — 或加 ``force=True`` 形参.

2. ``Container.set_dispatch_evt`` 是新公开 API (v8.1). 多次调用:
   第二次覆盖第一次? 还是 append? 应锁定为"覆盖"语义.

3. ``App._emit`` 把 event task 加入 _bg_tasks set, 完成时通过 done_callback
   移除. 重复 emit 同一 event 不应导致 _bg_tasks 计数翻倍 — 因为是 set, OK.
   但 App.stop() 后 _emit 应"丢弃" (不创建 task).

4. ``App._emit_message_delivered_events`` 跳过 target=None 的 Intent —
   audit_log/remember 等无 target 不会发 MessageDelivered. 这是设计契约.

Tests:
- :class:`TestPeerRegistryRegisterConflict` — 重复注册 raise
- :class:`TestContainerSetDispatchEvt` — 多次调用行为
- :class:`TestAppStopDropsEmits` — App.stop 后 _emit 不创建 task
- :class:`TestEmitMessageDeliveredSkipsNoTarget` — 无 target Intent 不发 MessageDelivered
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.intent import audit_log
from corepkg.crosscutting.pillar import Container
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import MessageDelivered
from corepkg.runtime.peer import Peer, PeerRegistry
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_raises,
    expect_true,
)


# ---------------------------------------------------------------------------
# Mock Peer
# ---------------------------------------------------------------------------


class _StubPeer(Peer):
    """最小 Peer 实现, 满足 ABC 接口."""

    def __init__(self, name: str) -> None:
        self.name = name

    async def send_text(
        self, content: str, *, at: list[str] | None = None, is_at_all: bool = False, **kw: Any
    ) -> bool:
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        return True

    async def stop(self) -> None:
        pass


# ---------------------------------------------------------------------------
# PeerRegistry
# ---------------------------------------------------------------------------


class TestPeerRegistryRegisterConflict:
    """PeerRegistry 重复注册同 name 应抛 ValueError."""

    @staticmethod
    def test_duplicate_register_raises() -> None:
        reg = PeerRegistry()
        reg.register(_StubPeer("a"))
        # 二次注册同 name 应 raise
        expect_raises(ValueError, reg.register, _StubPeer("a"))

    @staticmethod
    def test_different_names_succeed() -> None:
        reg = PeerRegistry()
        reg.register(_StubPeer("a"))
        reg.register(_StubPeer("b"))
        expect_equal(len(reg.all()), 2, "不同 name 应都能注册")

    @staticmethod
    def test_get_unknown_raises_keyerror() -> None:
        reg = PeerRegistry()
        expect_raises(KeyError, reg.get, "nonexistent")


# ---------------------------------------------------------------------------
# Container.set_dispatch_evt (v8.1 新 API)
# ---------------------------------------------------------------------------


class TestContainerSetDispatchEvt:
    """Container.set_dispatch_evt 应覆盖式语义."""

    @staticmethod
    def test_set_dispatch_evt_overrides_previous() -> None:
        """多次调用 set_dispatch_evt, 最后一次覆盖前面所有."""
        cont = Container(bus=EventBus())

        calls_a: list[Any] = []
        calls_b: list[Any] = []

        def fn_a(e: Any) -> None:
            calls_a.append(e)

        def fn_b(e: Any) -> None:
            calls_b.append(e)

        cont.set_dispatch_evt(fn_a)
        cont.set_dispatch_evt(fn_b)

        # 直接读 handlers._dispatch_evt 应 = fn_b
        expect_equal(
            cont.handlers._dispatch_evt,  # type: ignore[attr-defined]
            fn_b,
            "set_dispatch_evt 多次调用后, _dispatch_evt 应 = 最后传入的",
        )

    @staticmethod
    def test_set_dispatch_evt_to_none_disables() -> None:
        """传 None 表示禁用 dispatch_evt 回调."""
        cont = Container(bus=EventBus())

        def fn(e: Any) -> None:
            pass

        cont.set_dispatch_evt(fn)
        cont.set_dispatch_evt(None)
        expect_true(
            cont.handlers._dispatch_evt is None,  # type: ignore[attr-defined]
            "传 None 应禁用 dispatch_evt",
        )


# ---------------------------------------------------------------------------
# App._emit 行为
# ---------------------------------------------------------------------------


def _make_envelope() -> Envelope:
    return Envelope(
        type="test.event",
        text="ping",
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name="test_bot"),
    )


class TestAppStopDropsEmits:
    """App.stop() 之后 _emit 应丢弃 (不创建 task)."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_emit_after_stop_does_not_create_task() -> None:
        from app._container import App

        app = App()
        await app.start()
        try:
            initial_size = len(app._bg_tasks)
            env = _make_envelope()
            app._emit(env)  # 应入池
            expect_true(
                len(app._bg_tasks) > initial_size,
                f"emit 后 _bg_tasks 增长: {len(app._bg_tasks)} > {initial_size}",
            )
        finally:
            await app.stop()
        # stop 后 _emit 应直接丢弃
        pre_size = len(app._bg_tasks)
        app._emit(_make_envelope())  # 不应入池
        # 等待足够时间
        await asyncio.sleep(0.05)
        expect_true(
            len(app._bg_tasks) <= pre_size,
            f"stop 后 _emit 丢弃, _bg_tasks 不应增长, 实际 {len(app._bg_tasks)} vs {pre_size}",
        )


# ---------------------------------------------------------------------------
# _emit_message_delivered_events
# ---------------------------------------------------------------------------


class TestEmitMessageDeliveredSkipsNoTarget:
    """无 target 的 Intent (audit_log / remember) 不应发 MessageDelivered."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_audit_log_intent_no_message_delivered() -> None:
        from app._container import App

        app = App()
        delivered_events: list[MessageDelivered] = []

        sub = app.bus.subscribe(MessageDelivered, _capture(delivered_events))
        try:
            # 直接调 _emit_message_delivered_events, mock 它的输入
            # audit_log 无 target, apply_intents 会把 delivered 写成空 (因为 skipped)
            from corepkg.runtime.sender import DeliveryResult, SendResult

            audit = audit_log("test.action")
            fake_result = SendResult(
                succeeded=1,
                deliveries=(DeliveryResult(intent=audit, success=True),),
            )
            app._emit_message_delivered_events(fake_result, tid="t-1")
            await asyncio.sleep(0.05)
            expect_equal(
                len(delivered_events),
                0,
                f"audit_log (target=None) 不应发 MessageDelivered, 实际 {len(delivered_events)} 条",
            )
        finally:
            sub.unsubscribe()
            await app.stop()


def _capture(sink: list[Any]):
    async def _fn(e: Any) -> None:
        sink.append(e)

    return _fn
