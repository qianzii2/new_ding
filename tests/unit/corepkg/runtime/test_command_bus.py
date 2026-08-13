# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CommandBus + RaiseCommand 集成测试."""

from __future__ import annotations

import asyncio
from typing import Any, Never

import pytest

from app import App
from corepkg.contracts.commands import (
    CancelOrder,
    Command,
    CommandBus,
    CommandRaised,
)
from corepkg.contracts.envelope import Envelope
from corepkg.contracts.intent import Intent, audit_log, raise_command, send_text
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler as _handler
from tests.unit.corepkg.asserts import expect_equal, expect_in, expect_is, expect_true


class _TestCommandBase:
    @staticmethod
    def test_command_base_defaults() -> None:
        # 验证 Command 基类的 trace_id 字段存在且默认空
        c = CancelOrder(order_id="O1", reason="user")
        expect_equal(c.kind, "cancel_order", 'c.kind == "cancel_order"')
        expect_equal(c.order_id, "O1", 'c.order_id == "O1"')
        expect_equal(c.reason, "user", 'c.reason == "user"')
        expect_equal(c.trace_id, "", 'c.trace_id == ""')

        # 第二个独立实例验证两个 CancelOrder 之间彼此隔离, 不共享字段
        c2 = CancelOrder(order_id="O2", reason="auto")
        expect_equal(c2.order_id, "O2", 'c2.order_id == "O2"')
        expect_equal(c.order_id, "O1", 'c.order_id 仍 == "O1"')


class _TestCommandBusBasics:
    @pytest.mark.asyncio
    @staticmethod
    async def test_unsubscribed_dispatch_returns_empty() -> None:
        bus = CommandBus()
        result = await bus.dispatch(CancelOrder())
        expect_equal(result, [], "result == []")

    @staticmethod
    def test_subscribe_then_subscribed() -> None:
        bus = CommandBus()

        def h(cmd: CancelOrder) -> list[Intent]:
            return []

        bus.subscribe(CancelOrder, h)
        expect_true(bus.subscribed(CancelOrder), "bus.subscribed(CancelOrder)")
        # CancelOrder 是 sample; 尚未注册的任意 Command 子类都不应被订阅
        class _OtherCommand(Command, frozen=True, kw_only=True):
            kind: str = "other"

        expect_true(
            not bus.subscribed(_OtherCommand),
            "not bus.subscribed(_OtherCommand)",
        )
        expect_equal(bus.handler_count(), 1, "bus.handler_count() == 1")

    @pytest.mark.asyncio
    @staticmethod
    async def test_register_handler_returns_intents() -> None:
        bus = CommandBus()

        async def cancel_handler(cmd: CancelOrder) -> list[Intent]:
            await asyncio.sleep(0)
            return [send_text(f"订单 {cmd.order_id} 已取消")]

        bus.subscribe(CancelOrder, cancel_handler)
        intents = await bus.dispatch(CancelOrder(order_id="O1"))
        expect_equal(len(intents), 1, "len(intents) == 1")
        expect_equal(intents[0].kind, "send_text", 'intents[0].kind == "send_text"')
        expect_in("O1", intents[0].text, '"O1" in intents[0].text')

    @pytest.mark.asyncio
    @staticmethod
    async def test_handler_exception_returns_empty_not_raises() -> None:
        bus = CommandBus()

        async def boom(cmd: CancelOrder) -> Never:
            await asyncio.sleep(0)
            del cmd
            msg = "boom"
            raise RuntimeError(msg)

        bus.subscribe(CancelOrder, boom)
        result = await bus.dispatch(CancelOrder())
        expect_equal(result, [], "result == []")


class _TestRaiseCommandIntent:
    @staticmethod
    def test_raise_command_factory() -> None:
        cmd = CancelOrder(order_id="X")
        i = raise_command(cmd)
        expect_equal(i.kind, "raise_command", 'i.kind == "raise_command"')
        expect_is(i.payload["command"], cmd, 'i.payload["command"] is cmd')

    @staticmethod
    def test_raise_command_with_dataclass_payload() -> None:
        cmd = Command(kind="custom", trace_id="t1")
        i = raise_command(cmd)
        expect_equal(i.payload["command"].kind, "custom", 'i.payload["command"].kind == "custom"')


class _TestAppIntegration:
    @pytest.mark.asyncio
    @staticmethod
    async def test_app_dispatch_raise_command_invokes_bus() -> None:
        results: list[CancelOrder] = []

        async def handler(cmd: CancelOrder) -> list[Intent]:
            await asyncio.sleep(0)
            results.append(cmd)
            return [audit_log("order_cancelled", order_id=cmd.order_id)]

        app = App()
        app.install_command(CancelOrder, handler)

        # 构造一个 trace 内 raise_command 的 Intent,直接喂给 apply_intents 路径:

        @_handler(rules=[KeywordRule("hi")], block=True)
        def h(env: Envelope, send: Any) -> list[Intent]:
            # 业务 handler return RaiseCommand
            return [raise_command(CancelOrder(order_id="O99", reason="user"))]

        app.register_handler(h)

        env = Envelope(type="x", text="hi")
        await app.start()
        await app.dispatch(env)
        await app.stop()
        expect_equal(len(results), 1, "len(results) == 1")
        expect_equal(results[0].order_id, "O99", 'results[0].order_id == "O99"')


class _TestCommandRaisedEvent:
    """raise_command 触发 EventBus.dispatch(CommandRaised(...))."""

    @pytest.mark.asyncio
    @staticmethod
    async def test_raise_command_publishes_event() -> None:
        seen: list[CommandRaised] = []

        async def handler(cmd: CancelOrder) -> list[Intent]:
            await asyncio.sleep(0)
            del cmd
            return []

        app = App()
        app.install_command(CancelOrder, handler)
        # 订阅 CommandRaised
        app.bus.subscribe(CommandRaised, lambda ev: seen.append(ev) or asyncio.sleep(0))

        @_handler(rules=[KeywordRule("hi")], block=True)
        async def h(env: Envelope, send: Any) -> list[Intent]:
            await asyncio.sleep(0)
            del env, send
            return [raise_command(CancelOrder(order_id="O1"))]

        app.register_handler(h)
        await app.start()
        await app.dispatch(Envelope(type="x", text="hi"))
        # 给订阅者一点事件循环时间
        await asyncio.sleep(0.05)
        await app.stop()
        expect_true(len(seen) >= 1, "len(seen) >= 1")
        expect_equal(seen[0].command_kind, "cancel_order", 'seen[0].command_kind == "cancel_order"')


TestAppIntegration = _TestAppIntegration
TestCommandBase = _TestCommandBase
TestCommandBusBasics = _TestCommandBusBasics
TestCommandRaisedEvent = _TestCommandRaisedEvent
TestRaiseCommandIntent = _TestRaiseCommandIntent
