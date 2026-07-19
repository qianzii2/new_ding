"""CommandBus + RaiseCommand 集成测试(PR-15)。"""

from __future__ import annotations

import pytest

from corepkg.contracts.commands import (
    CancelOrder, Command, CommandBus, CommandRaised, SwapOnCall,
)
from corepkg.contracts.intent import Intent, RaiseCommand
from corepkg.contracts.envelope import Envelope, Target


class TestCommandBase:
    def test_command_is_dataclass(self) -> None:
        c = CancelOrder(order_id="O1", reason="user")
        assert c.kind == "cancel_order"
        assert c.order_id == "O1"
        assert c.reason == "user"
        assert c.trace_id == ""

    def test_swap_on_call_fields(self) -> None:
        c = SwapOnCall(from_user="alice", to_user="bob", window="2026-07-18")
        assert c.kind == "swap_on_call"
        assert c.from_user == "alice"
        assert c.to_user == "bob"


class TestCommandBusBasics:
    @pytest.mark.asyncio
    async def test_unsubscribed_dispatch_returns_empty(self) -> None:
        bus = CommandBus()
        result = await bus.dispatch(CancelOrder())
        assert result == []

    def test_subscribe_then_subscribed(self) -> None:
        bus = CommandBus()

        async def h(cmd):
            return []

        bus.subscribe(CancelOrder, h)
        assert bus.subscribed(CancelOrder)
        assert not bus.subscribed(SwapOnCall)
        assert bus.handler_count() == 1

    @pytest.mark.asyncio
    async def test_register_handler_returns_intents(self) -> None:
        bus = CommandBus()

        async def cancel_handler(cmd: CancelOrder) -> list[Intent]:
            from corepkg.contracts.intent import SendText
            return [SendText(f"订单 {cmd.order_id} 已取消")]

        bus.subscribe(CancelOrder, cancel_handler)
        intents = await bus.dispatch(CancelOrder(order_id="O1"))
        assert len(intents) == 1
        assert intents[0].kind == "send_text"
        assert "O1" in intents[0].payload["text"]

    @pytest.mark.asyncio
    async def test_handler_exception_returns_empty_not_raises(self) -> None:
        bus = CommandBus()

        async def boom(cmd):
            raise RuntimeError("boom")

        bus.subscribe(CancelOrder, boom)
        result = await bus.dispatch(CancelOrder())
        assert result == []


class TestRaiseCommandIntent:
    def test_raise_command_factory(self) -> None:
        cmd = CancelOrder(order_id="X")
        i = RaiseCommand(cmd)
        assert i.kind == "raise_command"
        assert i.payload["command"] is cmd

    def test_raise_command_with_dataclass_payload(self) -> None:
        cmd = Command(kind="custom", trace_id="t1")
        i = RaiseCommand(cmd)
        assert i.payload["command"].kind == "custom"


class TestAppIntegration:
    @pytest.mark.asyncio
    async def test_app_dispatch_raise_command_invokes_bus(self) -> None:
        from app import App

        results: list[CancelOrder] = []

        async def handler(cmd: CancelOrder) -> list[Intent]:
            results.append(cmd)
            from corepkg.contracts.intent import AuditLog
            return [AuditLog("order_cancelled", order_id=cmd.order_id)]

        app = App()
        app.install_command(CancelOrder, handler)

        # 构造一个 trace 内 raise_command 的 Intent,直接喂给 apply_intents 路径:
        from app import IntentRaised

        from corepkg.contracts.rule import KeywordRule
        from corepkg.runtime.handler import handler as _handler

        @_handler(rules=[KeywordRule("hi")], block=True)
        async def h(env, send):
            # 业务 handler return RaiseCommand
            return [RaiseCommand(CancelOrder(order_id="O99", reason="user"))]

        app.register_handler(h)

        env = Envelope(type="x", text="hi")
        await app.dispatch(env)
        assert len(results) == 1
        assert results[0].order_id == "O99"


class TestCommandRaisedEvent:
    """raise_command 触发 EventBus.dispatch(CommandRaised(...))。"""

    @pytest.mark.asyncio
    async def test_raise_command_publishes_event(self) -> None:
        from app import App

        seen: list[CommandRaised] = []

        async def handler(cmd: CancelOrder) -> list[Intent]:
            return []

        app = App()
        app.install_command(CancelOrder, handler)
        # 订阅 CommandRaised
        app.bus.subscribe(CommandRaised, lambda ev: seen.append(ev) or asyncio.sleep(0))
        import asyncio

        from corepkg.contracts.rule import KeywordRule
        from corepkg.runtime.handler import handler as _handler

        @_handler(rules=[KeywordRule("hi")], block=True)
        async def h(env, send):
            return [RaiseCommand(CancelOrder(order_id="O1"))]

        app.register_handler(h)
        await app.dispatch(Envelope(type="x", text="hi"))
        # 给订阅者一点事件循环时间
        await asyncio.sleep(0.05)
        assert len(seen) >= 1
        assert seen[0].command_kind == "cancel_order"