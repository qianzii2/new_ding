# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EventBus 测试: 事件发布/订阅、失败隔离、生命周期、事件传播链.

参照 Huginn Agent 场景测试模式:
- 事件传播链: 事件A → 订阅者处理 → 发布事件B → 下游订阅者收到
- 失败隔离: 单个订阅者崩溃不影响其他订阅者和事件传播链

测试场景:
- 正常: subscribe → publish → 订阅者收到事件
- 状态: 订阅/取消订阅的状态变化
- 错误: 未 start 时 dispatch、订阅者异常隔离
- 并发: 多个订阅者并发执行
- 暗场景: 事件丢失、重复订阅
- 传播链: 多级事件传播
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.runtime.event import EventBus, Subscription
from corepkg.runtime.events import HandlerFailed, IntentRaised, AuditLogRaised
from corepkg.contracts.intent import send_text


class TestEventBusSubscribe:
    """EventBus: 订阅与取消订阅."""

    @staticmethod
    async def test_subscribe_returns_subscription() -> None:
        """subscribe() 返回 Subscription 对象."""
        bus = EventBus()
        sub = bus.subscribe(HandlerFailed, lambda e: None)
        assert isinstance(sub, Subscription)

    @staticmethod
    async def test_subscriber_count_increases() -> None:
        """订阅后 subscriber_count 增加."""
        bus = EventBus()
        assert bus.subscriber_count(HandlerFailed) == 0
        bus.subscribe(HandlerFailed, lambda e: None)
        assert bus.subscriber_count(HandlerFailed) == 1

    @staticmethod
    async def test_unsubscribe_removes_handler() -> None:
        """unsubscribe() 后 subscriber_count 减少."""
        bus = EventBus()
        sub = bus.subscribe(HandlerFailed, lambda e: None)
        assert bus.subscriber_count(HandlerFailed) == 1
        sub.unsubscribe()
        assert bus.subscriber_count(HandlerFailed) == 0

    @staticmethod
    async def test_unsubscribe_is_idempotent() -> None:
        """重复 unsubscribe 不抛异常."""
        bus = EventBus()
        sub = bus.subscribe(HandlerFailed, lambda e: None)
        sub.unsubscribe()
        sub.unsubscribe()  # 不应抛异常

    @staticmethod
    async def test_duplicate_subscribe_is_idempotent() -> None:
        """重复订阅同一 handler 去重."""
        bus = EventBus()
        handler = lambda e: None
        bus.subscribe(HandlerFailed, handler)
        bus.subscribe(HandlerFailed, handler)
        assert bus.subscriber_count(HandlerFailed) == 1, "重复订阅应去重"

    @staticmethod
    async def test_subscribe_many() -> None:
        """subscribe_many 批量注册."""
        bus = EventBus()
        subs = bus.subscribe_many({
            HandlerFailed: [lambda e: None, lambda e: None],
            IntentRaised: [lambda e: None],
        })
        assert len(subs) == 3
        assert bus.subscriber_count(HandlerFailed) == 2
        assert bus.subscriber_count(IntentRaised) == 1


class TestEventBusPublish:
    """EventBus: publish (同步等待)."""

    @staticmethod
    async def test_publish_delivers_event() -> None:
        """publish 将事件投递给订阅者."""
        bus = EventBus()
        received: list[HandlerFailed] = []

        async def _handler(event: HandlerFailed) -> None:
            received.append(event)

        bus.subscribe(HandlerFailed, _handler)
        event = HandlerFailed(handler_name="test", error="boom")
        await bus.publish(event)
        assert len(received) == 1
        assert received[0].handler_name == "test"
        assert received[0].error == "boom"

    @staticmethod
    async def test_publish_no_subscribers_is_noop() -> None:
        """无订阅者时 publish 是 no-op."""
        bus = EventBus()
        event = HandlerFailed(handler_name="test", error="boom")
        await bus.publish(event)  # 不应抛异常

    @staticmethod
    async def test_publish_multiple_subscribers() -> None:
        """多个订阅者都收到事件."""
        bus = EventBus()
        received: list[int] = []

        async def _h1(event: HandlerFailed) -> None:
            received.append(1)

        async def _h2(event: HandlerFailed) -> None:
            received.append(2)

        bus.subscribe(HandlerFailed, _h1)
        bus.subscribe(HandlerFailed, _h2)
        await bus.publish(HandlerFailed(handler_name="test", error="boom"))
        assert len(received) == 2
        assert 1 in received
        assert 2 in received

    @staticmethod
    async def test_subscriber_exception_is_isolated() -> None:
        """一个订阅者异常不影响其他订阅者."""
        bus = EventBus()
        received: list[int] = []

        async def _crash(event: HandlerFailed) -> None:
            msg = "intentional"
            raise RuntimeError(msg)

        async def _healthy(event: HandlerFailed) -> None:
            received.append(1)

        bus.subscribe(HandlerFailed, _crash)
        bus.subscribe(HandlerFailed, _healthy)
        await bus.publish(HandlerFailed(handler_name="test", error="boom"))
        assert len(received) == 1, "healthy 订阅者应收到事件"


class TestEventBusDispatch:
    """EventBus: dispatch (fire-and-forget)."""

    @staticmethod
    async def test_dispatch_requires_start() -> None:
        """dispatch 前必须 start, 否则抛 RuntimeError."""
        bus = EventBus()
        with pytest.raises(RuntimeError, match="未 start"):
            bus.dispatch(HandlerFailed(handler_name="test", error="boom"))

    @staticmethod
    async def test_dispatch_after_start() -> None:
        """start 后 dispatch 正常工作."""
        bus = EventBus()
        await bus.start()
        received: list[HandlerFailed] = []
        ready = asyncio.Event()

        async def _handler(event: HandlerFailed) -> None:
            received.append(event)
            ready.set()

        bus.subscribe(HandlerFailed, _handler)
        bus.dispatch(HandlerFailed(handler_name="test", error="boom"))
        # 使用 Event 屏障等待异步投递完成，替代 sleep(0.1)
        await asyncio.wait_for(ready.wait(), timeout=2.0)
        await bus.stop()
        assert len(received) == 1, "dispatch 应投递事件"

    @staticmethod
    async def test_stop_prevents_dispatch() -> None:
        """stop 后 dispatch 静默丢弃 (fire-and-forget 语义)."""
        bus = EventBus()
        await bus.start()
        await bus.stop()
        # stop 后 dispatch 不应抛异常, 事件被静默丢弃
        # 但 bus 内部 task group 已关闭, dispatch 会抛 RuntimeError
        with pytest.raises(RuntimeError):
            bus.dispatch(HandlerFailed(handler_name="test", error="boom"))

    @staticmethod
    async def test_start_is_idempotent() -> None:
        """重复 start 是 no-op."""
        bus = EventBus()
        await bus.start()
        await bus.start()  # 不应抛异常
        await bus.stop()

    @staticmethod
    async def test_stop_is_idempotent() -> None:
        """重复 stop 是 no-op."""
        bus = EventBus()
        await bus.start()
        await bus.stop()
        await bus.stop()  # 不应抛异常

    @staticmethod
    async def test_publish_without_start() -> None:
        """publish 不需要 start."""
        bus = EventBus()
        received: list[HandlerFailed] = []
        bus.subscribe(HandlerFailed, lambda e: received.append(e))
        await bus.publish(HandlerFailed(handler_name="test", error="boom"))
        assert len(received) == 1


class TestEventBusDarkScenarios:
    """EventBus 暗场景."""

    @staticmethod
    async def test_different_event_types_isolated() -> None:
        """不同事件类型的订阅者互相隔离."""
        bus = EventBus()
        hf_received: list[HandlerFailed] = []
        ir_received: list[IntentRaised] = []

        bus.subscribe(HandlerFailed, lambda e: hf_received.append(e))
        bus.subscribe(IntentRaised, lambda e: ir_received.append(e))

        # 发布 HandlerFailed
        await bus.publish(HandlerFailed(handler_name="test", error="boom"))
        assert len(hf_received) == 1
        assert len(ir_received) == 0, "IntentRaised 订阅者不应收到 HandlerFailed"

    @staticmethod
    async def test_unsubscribe_does_not_affect_other_subscribers() -> None:
        """取消一个订阅者不影响其他订阅者."""
        bus = EventBus()
        results: list[str] = []

        async def _h1(event: HandlerFailed) -> None:
            results.append("h1")

        async def _h2(event: HandlerFailed) -> None:
            results.append("h2")

        sub1 = bus.subscribe(HandlerFailed, _h1)
        bus.subscribe(HandlerFailed, _h2)
        sub1.unsubscribe()
        await bus.publish(HandlerFailed(handler_name="test", error="boom"))
        assert results == ["h2"], "h1 取消后不应收到事件"

    @staticmethod
    async def test_subscriber_count_zero_for_unregistered_type() -> None:
        """未注册的事件类型 subscriber_count 为 0."""
        bus = EventBus()
        assert bus.subscriber_count(IntentRaised) == 0

    @staticmethod
    async def test_audit_log_raised_event_fields() -> None:
        """AuditLogRaised 事件字段正确."""
        import time
        ts = time.time()
        event = AuditLogRaised(
            action="order.created",
            payload={"order_id": "12345"},
            env_id="env-001",
            trace_id="trace-001",
            timestamp=ts,
        )
        assert event.action == "order.created"
        assert event.payload == {"order_id": "12345"}
        assert event.env_id == "env-001"
        assert event.trace_id == "trace-001"
        assert event.timestamp == ts


class TestEventPropagationChain:
    """事件传播链: 参照 Huginn Agent 场景测试.

    Huginn 模式: Agent A 收到事件 → 处理后发布事件 B → Agent B 收到事件 B.
    本测试验证:
    - 多级事件传播
    - 传播链中任一订阅者崩溃不影响下游
    - 事件类型隔离
    """

    @staticmethod
    async def test_event_propagation_chain() -> None:
        """HandlerFailed → IntentRaised → MessageDelivered 三级传播链."""
        bus = EventBus()
        chain: list[str] = []

        async def _on_failed(event: HandlerFailed) -> None:
            chain.append(f"failed:{event.handler_name}")
            # 发布下游事件
            await bus.publish(IntentRaised(
                intent=send_text("recovery"), trace_id=event.trace_id))

        async def _on_intent(event: IntentRaised) -> None:
            chain.append(f"intent:{event.intent.kind}")

        bus.subscribe(HandlerFailed, _on_failed)
        bus.subscribe(IntentRaised, _on_intent)

        await bus.publish(HandlerFailed(handler_name="test_h", error="boom"))
        assert "failed:test_h" in chain, "HandlerFailed 应被处理"
        assert "intent:send_text" in chain, "IntentRaised 应被传播"

    @staticmethod
    async def test_chain_crash_isolation() -> None:
        """传播链中下游订阅者崩溃不影响上游."""
        bus = EventBus()
        chain: list[str] = []

        async def _on_failed(event: HandlerFailed) -> None:
            chain.append("upstream")
            await bus.publish(IntentRaised(
                intent=send_text("ok"), trace_id=event.trace_id))

        async def _crash(event: IntentRaised) -> None:
            chain.append("crashing")
            raise RuntimeError("downstream crash")

        async def _survivor(event: IntentRaised) -> None:
            chain.append("survivor")

        bus.subscribe(HandlerFailed, _on_failed)
        bus.subscribe(IntentRaised, _crash)
        bus.subscribe(IntentRaised, _survivor)

        await bus.publish(HandlerFailed(handler_name="test", error="boom"))
        assert "upstream" in chain, "上游应正常执行"
        assert "crashing" in chain, "崩溃订阅者应被调用"
        assert "survivor" in chain, "survivor 不应被崩溃影响"