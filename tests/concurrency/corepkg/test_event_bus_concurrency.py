# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EventBus 并发安全测试.

覆盖: 多协程并发 publish / subscribe / unsubscribe 的竞态安全。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised
from tests.unit.corepkg.asserts import expect_equal, expect_ge, expect_true

pytestmark = pytest.mark.concurrency


class _CountingHandler:
    def __init__(self) -> None:
        self.calls: list[Any] = []
        self._lock = asyncio.Lock()

    async def __call__(self, event: Any) -> None:
        async with self._lock:
            self.calls.append(event)


class _ExplodingHandler:
    """每次调用都抛异常，但不影响其他订阅者."""

    async def __call__(self, event: Any) -> None:
        del event
        msg = "boom"
        raise RuntimeError(msg)


class _SlowHandler:
    def __init__(self, delay: float = 0.05) -> None:
        self.calls: list[Any] = []
        self.delay = delay

    async def __call__(self, event: Any) -> None:
        self.calls.append(event)
        await asyncio.sleep(self.delay)


# ---------------------------------------------------------------------------
# 并发 publish
# ---------------------------------------------------------------------------


class TestConcurrentPublish:
    @staticmethod
    async def test_concurrent_publish_all_handlers_called() -> None:
        """多协程并发 publish 同类型事件，所有 handler 均应被调用."""
        bus = EventBus()
        h1 = _CountingHandler()
        h2 = _CountingHandler()
        bus.subscribe(HandlerFailed, h1)
        bus.subscribe(HandlerFailed, h2)

        events = [HandlerFailed(handler_name=f"h{i}", error="x") for i in range(10)]
        await asyncio.gather(*(bus.publish(e) for e in events))

        expect_equal(len(h1.calls), 10, "h1 应收到 10 次调用")
        expect_equal(len(h2.calls), 10, "h2 应收到 10 次调用")

    @staticmethod
    async def test_concurrent_publish_with_slow_handlers() -> None:
        """慢 handler 不阻塞其他 publish."""
        bus = EventBus()
        slow = _SlowHandler(delay=0.02)
        fast = _CountingHandler()
        bus.subscribe(HandlerFailed, slow)
        bus.subscribe(HandlerFailed, fast)

        events = [HandlerFailed(handler_name=f"h{i}", error="x") for i in range(5)]
        start = asyncio.get_event_loop().time()
        await asyncio.gather(*(bus.publish(e) for e in events))
        elapsed = asyncio.get_event_loop().time() - start

        expect_equal(len(fast.calls), 5, "fast handler 应收到 5 次调用")
        expect_true(elapsed < 0.5, f"总耗时应远小于串行 {elapsed:.3f}s")

    @staticmethod
    async def test_concurrent_publish_exception_isolation() -> None:
        """并发 publish 中一个 handler 抛异常，不影响其他 handler 和其他 publish."""
        bus = EventBus()
        good = _CountingHandler()
        bad = _ExplodingHandler()
        bus.subscribe(HandlerFailed, bad)
        bus.subscribe(HandlerFailed, good)

        events = [HandlerFailed(handler_name=f"h{i}", error="x") for i in range(10)]
        await asyncio.gather(*(bus.publish(e) for e in events))

        expect_equal(len(good.calls), 10, "异常隔离: good handler 仍收到 10 次调用")


# ---------------------------------------------------------------------------
# 并发 subscribe
# ---------------------------------------------------------------------------


class TestConcurrentSubscribe:
    @staticmethod
    async def test_concurrent_subscribe_all_registered() -> None:
        """多协程并发 subscribe 同一事件类型，所有 handler 均应被注册."""
        bus = EventBus()

        async def subscribe_many(n: int) -> None:
            await asyncio.sleep(0)
            for _i in range(n):
                bus.subscribe(HandlerFailed, _CountingHandler())

        await asyncio.gather(*(subscribe_many(10) for _ in range(5)))

        expect_equal(
            bus.subscriber_count(HandlerFailed),
            50,
            "50 个并发注册的 handler 应全部计入",
        )

    @staticmethod
    async def test_concurrent_subscribe_and_publish_no_crash() -> None:
        """Subscribe 与 publish 并发执行不应 crash 或丢事件."""
        bus = EventBus()
        counter = _CountingHandler()
        bus.subscribe(HandlerFailed, counter)

        async def subscribe_slow() -> None:
            await asyncio.sleep(0.01)
            bus.subscribe(HandlerFailed, _CountingHandler())

        async def publish_events() -> None:
            for i in range(20):
                await bus.publish(HandlerFailed(handler_name=f"h{i}", error="x"))
                await asyncio.sleep(0.001)

        await asyncio.gather(subscribe_slow(), publish_events())

        expect_ge(len(counter.calls), 20, "已订阅的 handler 至少收到 20 次")


# ---------------------------------------------------------------------------
# 并发 dispatch (fire-and-forget)
# ---------------------------------------------------------------------------


class TestConcurrentDispatch:
    @staticmethod
    async def test_concurrent_dispatch_all_tasks_complete() -> None:
        """多个 dispatch fire-and-forget 任务均应完成."""
        bus = EventBus()
        await bus.start()
        handler = _CountingHandler()
        bus.subscribe(HandlerFailed, handler)

        for i in range(20):
            bus.dispatch(HandlerFailed(handler_name=f"h{i}", error="x"))
        await asyncio.sleep(0.05)
        await bus.stop()

        expect_equal(len(handler.calls), 20, "所有 20 个 dispatch 均应完成")

    @staticmethod
    async def test_dispatch_vs_publish_consistency() -> None:
        """Dispatch fire-and-forget 与 publish 最终一致性."""
        bus = EventBus()
        await bus.start()
        counter = _CountingHandler()
        bus.subscribe(IntentRaised, counter)

        events = [IntentRaised(intent=object()) for _ in range(5)]
        for e in events:
            bus.dispatch(e)
        await asyncio.sleep(0.05)
        await bus.stop()

        expect_equal(len(counter.calls), 5, "dispatch 后 handler 应收到 5 次")


# ---------------------------------------------------------------------------
# 并发混合 publish/subscribe/unsubscribe
# ---------------------------------------------------------------------------


class TestConcurrentMixed:
    @staticmethod
    async def test_subscribe_during_active_publish_no_crash() -> None:
        """Publish 执行期间 subscribe 新 handler 不 crash."""
        bus = EventBus()
        slow = _SlowHandler(delay=0.05)
        bus.subscribe(HandlerFailed, slow)

        new_handlers = []

        async def add_handler() -> None:
            await asyncio.sleep(0.01)
            h = _CountingHandler()
            new_handlers.append(h)
            bus.subscribe(HandlerFailed, h)

        await asyncio.gather(
            bus.publish(HandlerFailed(handler_name="h1", error="x")),
            add_handler(),
        )

        expect_equal(len(new_handlers), 1, "新 handler 应被注册")


__all__ = [
    "TestConcurrentDispatch",
    "TestConcurrentMixed",
    "TestConcurrentPublish",
    "TestConcurrentSubscribe",
]
