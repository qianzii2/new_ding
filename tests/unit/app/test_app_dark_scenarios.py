# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 生命周期暗场景测试.

测试场景:
- stop() 后 dispatch 被拒绝 (RuntimeError)
- stop() 后 _emit 丢弃事件 (不抛异常)
- start() 幂等: 已在 READY 时跳过
- stop() → start() 重新启动
- hop_limit 截断
- 幂等跳过已处理消息
"""

from __future__ import annotations

import pytest

from app._container import App, AppLifecycle
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.runtime.event import EventBus


class TestAppStopDarkScenarios:
    """App.stop() 后的暗场景."""

    @pytest.mark.asyncio
    async def test_dispatch_after_stop_raises(self):
        """stop() 后 dispatch 抛 RuntimeError."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        await app.start()
        await app.stop()

        env = Envelope(
            id="test-001",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello",
        )
        with pytest.raises(RuntimeError, match="已 stop"):
            await app.dispatch(env)

    @pytest.mark.asyncio
    async def test_stop_then_start_then_dispatch(self):
        """stop() 后 start() 重新启动，可正常 dispatch."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        await app.start()
        await app.stop()
        await app.start()

        env = Envelope(
            id="test-002",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello after restart",
        )
        await app.dispatch(env)
        await app.stop()

    @pytest.mark.asyncio
    async def test_start_when_already_ready_is_noop(self):
        """已在 READY 状态时 start() 是 no-op."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        await app.start()
        assert app._lifecycle == AppLifecycle.READY
        await app.start()
        assert app._lifecycle == AppLifecycle.READY
        await app.stop()

    @pytest.mark.asyncio
    async def test_stop_idempotent(self):
        """重复 stop() 是 no-op."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        await app.start()
        await app.stop()
        await app.stop()

    @pytest.mark.asyncio
    async def test_stop_then_emit_drops_event(self):
        """stop() 后 _emit 丢弃事件，不抛异常."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        await app.start()
        await app.stop()
        from corepkg.runtime.events import HandlerFailed
        app._emit(HandlerFailed(handler_name="test", error="ignored"))

    @pytest.mark.asyncio
    async def test_lifecycle_transitions(self):
        """App 生命周期: STOPPED → STARTING → READY → STOPPING → STOPPED."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        assert app._lifecycle == AppLifecycle.STOPPED
        await app.start()
        assert app._lifecycle == AppLifecycle.READY
        await app.stop()
        assert app._lifecycle == AppLifecycle.STOPPED


class TestHopLimit:
    """hop_limit 截断测试."""

    @pytest.mark.asyncio
    async def test_hop_limit_exceeded_drops(self):
        """hop_count 超过 hop_limit 时 dispatch 丢弃消息."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False,
                  hop_limit=5)
        await app.start()

        env = Envelope(
            id="test-hop",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello",
            hop_count=5,
        )
        await app.dispatch(env)
        await app.stop()

    @pytest.mark.asyncio
    async def test_hop_count_below_limit_processed(self):
        """hop_count 低于 limit 时正常处理."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False,
                  hop_limit=5)
        await app.start()

        env = Envelope(
            id="test-hop-ok",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello",
            hop_count=3,
        )
        await app.dispatch(env)
        await app.stop()


class TestAppConfigValidation:
    """App 配置校验暗场景."""

    @staticmethod
    def test_validate_configuration_missing_dep():
        """handler 声明未注册的 dep 时 validate_configuration 抛 ValueError."""
        from corepkg.contracts.rule import KeywordRule
        from corepkg.runtime.handler import handler

        @handler(
            name="test_missing_dep",
            rules=[KeywordRule("test")],
            deps=["nonexistent_dep"],
        )
        async def _h(env, send, *, nonexistent_dep=None):
            return []

        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        app.register_handler(_h)
        with pytest.raises(ValueError, match="handler 依赖未注册"):
            app.validate_configuration()

    @staticmethod
    def test_register_duplicate_dep_raises():
        """注册同名 dep 抛出 ValueError."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        app.register_dep(my_service="first")
        with pytest.raises(ValueError, match="已存在"):
            app.register_dep(my_service="second")

    @staticmethod
    def test_register_dep_force_overwrites():
        """register_dep_force 强制覆盖."""
        app = App(use_rate_limit=False, use_topic_router=False,
                  use_otel_trace=False, use_idempotency=False,
                  use_resilience=False, use_audit_sink=False)
        app.register_dep(my_service="first")
        app.register_dep_force(my_service="second")
        assert app.deps["my_service"] == "second"


class TestEventBusDarkScenarios:
    """EventBus 暗场景."""

    @pytest.mark.asyncio
    async def test_dispatch_before_start_raises(self):
        """start() 前 dispatch 抛 RuntimeError."""
        bus = EventBus()
        from corepkg.runtime.events import HandlerFailed
        event = HandlerFailed(handler_name="test", error="boom")
        with pytest.raises(RuntimeError, match="未 start"):
            bus.dispatch(event)

    @pytest.mark.asyncio
    async def test_subscriber_exception_isolated(self):
        """订阅者异常不影响其他订阅者."""
        bus = EventBus()
        await bus.start()
        results: list[str] = []

        async def good_handler(event):
            results.append("good")

        async def bad_handler(event):
            msg = "boom"
            raise RuntimeError(msg)

        from corepkg.runtime.events import HandlerFailed
        event = HandlerFailed(handler_name="test", error="test")

        bus.subscribe(HandlerFailed, bad_handler)
        bus.subscribe(HandlerFailed, good_handler)
        await bus.publish(event)
        await bus.stop()
        assert "good" in results, "异常订阅者不应影响其他订阅者"

    @pytest.mark.asyncio
    async def test_publish_no_subscribers_noop(self):
        """无订阅者时 publish 是 no-op."""
        bus = EventBus()
        await bus.start()
        from corepkg.runtime.events import HandlerFailed
        event = HandlerFailed(handler_name="test", error="test")
        await bus.publish(event)
        await bus.stop()


__all__ = [
    "TestAppConfigValidation",
    "TestAppStopDarkScenarios",
    "TestEventBusDarkScenarios",
    "TestHopLimit",
]
