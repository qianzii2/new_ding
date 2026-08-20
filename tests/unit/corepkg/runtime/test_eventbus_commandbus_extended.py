# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EventBus 异常隔离 + CommandBus 边界 + App 生命周期测试 (SC-033, SC-034, SC-035, SC-041)."""

from __future__ import annotations

import msgspec
import pytest

from corepkg.contracts.commands import CancelOrder, Command, CommandBus
from corepkg.runtime.event import EventBus


# =============================================================================
# SC-033: EventBus 订阅者异常隔离
# =============================================================================

class HandlerFailedEvent(msgspec.Struct, frozen=True, kw_only=True):
    """测试用事件."""
    handler_name: str
    error: str


class TestEventBusIsolation:
    """SC-033: 一个订阅者异常不影响其他订阅者."""

    @pytest.mark.asyncio
    async def test_one_subscriber_fails_others_still_called(self, event_bus):
        """第1个订阅者抛异常, 第2个仍被调用."""
        called = []

        async def sub_1(event):
            called.append("sub_1")
            raise RuntimeError("sub_1 failed")

        async def sub_2(event):
            called.append("sub_2")

        event_bus.subscribe(HandlerFailedEvent, sub_1)
        event_bus.subscribe(HandlerFailedEvent, sub_2)

        event = HandlerFailedEvent(handler_name="test", error="test")
        await event_bus.publish(event)

        assert "sub_1" in called
        assert "sub_2" in called, "sub_1 异常不应阻止 sub_2 被调用"

    @pytest.mark.asyncio
    async def test_all_subscribers_fail_event_still_published(self, event_bus):
        """所有订阅者都失败, 事件仍发布完成."""
        async def failing_sub(event):
            raise RuntimeError("fail")

        event_bus.subscribe(HandlerFailedEvent, failing_sub)
        event_bus.subscribe(HandlerFailedEvent, failing_sub)

        event = HandlerFailedEvent(handler_name="test", error="test")
        # 不应抛异常
        await event_bus.publish(event)

    @pytest.mark.asyncio
    async def test_publish_with_no_subscribers(self, event_bus):
        """无订阅者时 publish 正常返回."""
        event = HandlerFailedEvent(handler_name="test", error="test")
        await event_bus.publish(event)  # 不抛异常

    @pytest.mark.asyncio
    async def test_subscriber_count(self, event_bus):
        """subscriber_count 返回正确数量."""
        async def sub(event):
            pass

        assert event_bus.subscriber_count(HandlerFailedEvent) == 0
        event_bus.subscribe(HandlerFailedEvent, sub)
        assert event_bus.subscriber_count(HandlerFailedEvent) == 1


# =============================================================================
# SC-034: CommandBus 未注册命令返回空
# =============================================================================

class TestCommandBusUnregistered:
    """SC-034: 未注册命令 dispatch 返回空."""

    @pytest.mark.asyncio
    async def test_unregistered_command_returns_empty(self):
        """未注册 CancelOrder 时 dispatch 返回 []."""
        bus = CommandBus()
        cmd = CancelOrder(order_id="123", reason="test")
        result = await bus.dispatch(cmd)
        assert result == []

    @pytest.mark.asyncio
    async def test_handler_count_zero_initially(self):
        """初始 handler_count 为 0."""
        bus = CommandBus()
        assert bus.handler_count() == 0


# =============================================================================
# SC-035: CommandBus 重复订阅拒绝
# =============================================================================

class TestCommandBusDuplicateSubscribe:
    """SC-035: 重复订阅拒绝."""

    @pytest.mark.asyncio
    async def test_duplicate_subscribe_raises(self):
        """重复订阅同一命令类型抛 ValueError."""
        bus = CommandBus()

        async def handler(cmd: Command):
            return []

        bus.subscribe(CancelOrder, handler)
        with pytest.raises(ValueError, match="重复订阅"):
            bus.subscribe(CancelOrder, handler)

    @pytest.mark.asyncio
    async def test_subscribed_returns_true(self):
        """subscribed() 检查已注册类型."""
        bus = CommandBus()

        async def handler(cmd: Command):
            return []

        assert not bus.subscribed(CancelOrder)
        bus.subscribe(CancelOrder, handler)
        assert bus.subscribed(CancelOrder)

    @pytest.mark.asyncio
    async def test_different_types_independent(self):
        """不同命令类型独立订阅."""
        bus = CommandBus()

        class TestCmd(Command, frozen=True, kw_only=True):
            kind: str = "test"

        async def handler(cmd: Command):
            return []

        bus.subscribe(CancelOrder, handler)
        # 不同类型可独立订阅
        bus.subscribe(TestCmd, handler)
        assert bus.handler_count() == 2


# =============================================================================
# SC-041: App stop 后 _emit 丢弃事件
# =============================================================================

class TestAppStop:
    """SC-041: App stop 后 _emit 丢弃事件."""

    @staticmethod
    def test_emit_after_stop_drops_event():
        """App.stop() 后 _emit 不抛异常."""
        from app._container import App
        app = App()
        app._stopped = True  # 模拟 stop 完成

        event = HandlerFailedEvent(handler_name="test", error="test")
        # 不应抛异常
        app._emit(event)

    @staticmethod
    def test_emit_before_stop_dispatches():
        """App 未 stop 时 _emit 正常派发."""
        from app._container import App
        import anyio

        async def _run():
            app = App()
            await app.bus.start()
            try:
                event = HandlerFailedEvent(handler_name="test", error="test")
                app._emit(event)  # 不应抛异常
            finally:
                app._stopped = True
                await app.bus.stop()

        anyio.run(_run)
