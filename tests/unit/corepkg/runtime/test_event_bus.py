# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EventBus 行为测试."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

import pytest

from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised, MessageDelivered
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_not_none,
    expect_true,
)


class _CountingHandler:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def __call__(self, event: Any) -> None:
        self.calls.append(event)


class _ExplodingHandler:
    async def __call__(self, event: Any) -> None:
        del event
        msg = "boom"
        raise RuntimeError(msg)


class _SlowHandler:
    def __init__(self, delay: float = 0.05) -> None:
        self.delay = delay
        self.started = False
        self.finished = False

    async def __call__(self, _event: Any) -> None:
        self.started = True
        await asyncio.sleep(self.delay)
        self.finished = True


class _TestEventBusSubscribe:
    @staticmethod
    def test_subscribe_records_subscriber() -> None:
        bus = EventBus()
        handler = _CountingHandler()
        bus.subscribe(HandlerFailed, handler)
        expect_equal(bus.subscriber_count(HandlerFailed), 1, "订阅应计入计数")

    @staticmethod
    def test_subscribe_many_bulk_registers() -> None:
        bus = EventBus()
        h1 = _CountingHandler()
        h2 = _CountingHandler()
        bus.subscribe_many(
            {HandlerFailed: [h1, h2], IntentRaised: [h1]},
        )
        expect_equal(bus.subscriber_count(HandlerFailed), 2, "批量订阅应包含 2 个 handler")
        expect_equal(bus.subscriber_count(IntentRaised), 1, "批量订阅应包含 1 个 handler")
        expect_equal(bus.subscriber_count(MessageDelivered), 0, "未订阅事件计数为 0")

    @staticmethod
    def test_subscribe_deduplicates() -> None:
        """EventBus 自动去重: 同一 handler 多次订阅只注册一次, 防止重复触发."""
        bus = EventBus()
        handler = _CountingHandler()
        bus.subscribe(HandlerFailed, handler)
        bus.subscribe(HandlerFailed, handler)
        # 同一 handler 去重, 计数应为 1
        expect_equal(
            bus.subscriber_count(HandlerFailed),
            1,
            "EventBus 同一 handler 去重(多次订阅 → 只触发一次)",
        )


class _TestEventBusPublish:
    @staticmethod
    async def test_publish_calls_subscriber() -> None:
        bus = EventBus()
        handler = _CountingHandler()
        bus.subscribe(HandlerFailed, handler)
        await bus.publish(HandlerFailed(handler_name="h", error="x"))
        expect_equal(len(handler.calls), 1, "publish 后 handler 应被调用 1 次")
        expect_equal(handler.calls[0].handler_name, "h", "事件字段应原样传递")

    @staticmethod
    async def test_publish_no_subscribers_is_fast_noop() -> None:
        bus = EventBus()
        # 没有订阅者,publish 应直接返回不抛
        await bus.publish(HandlerFailed(handler_name="h", error="x"))

    @staticmethod
    async def test_publish_awaits_all_async_subscribers() -> None:
        """多个 async 订阅者会被 asyncio.gather 等待,直到全部完成."""
        bus = EventBus()
        slow = _SlowHandler(delay=0.05)
        fast = _CountingHandler()
        bus.subscribe_many({HandlerFailed: [slow, fast]})
        await bus.publish(HandlerFailed(handler_name="h", error="x"))
        expect_true(slow.finished, "publish 应等到 slow handler 完成")
        expect_equal(len(fast.calls), 1, "publish 后 fast handler 应被调用 1 次")

    @staticmethod
    async def test_publish_isolates_subscriber_exceptions(
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        bus = EventBus()
        good = _CountingHandler()
        bad = _ExplodingHandler()
        bus.subscribe_many({HandlerFailed: [bad, good]})
        with caplog.at_level(logging.WARNING, logger="corepkg.runtime.event"):
            # 即使一个订阅者抛异常,publish 也不抛
            await bus.publish(HandlerFailed(handler_name="h", error="x"))
        expect_equal(len(good.calls), 1, "异常隔离:另一个订阅者仍被调用")
        # warning 日志应包含 "subscriber raised"
        expect_true(
            any("subscriber raised" in rec.message for rec in caplog.records),
            "异常应被记录为 warning",
        )


class _TestEventBusDispatch:
    @staticmethod
    async def test_dispatch_returns_awaitable_task() -> None:
        bus = EventBus()
        handler = _CountingHandler()
        bus.subscribe(HandlerFailed, handler)
        task = bus.dispatch(HandlerFailed(handler_name="h", error="x"))
        expect_not_none(task, "dispatch 应返回 Task")
        await task
        expect_equal(len(handler.calls), 1, "await task 后 handler 应被调用")

    @staticmethod
    async def test_dispatch_handles_no_subscribers() -> None:
        bus = EventBus()
        task = bus.dispatch(HandlerFailed(handler_name="h", error="x"))
        with contextlib.suppress(asyncio.CancelledError):
            await task


class _TestEventBusTypeIsolation:
    @staticmethod
    async def test_subscribers_only_receive_matching_type() -> None:
        bus = EventBus()
        handler = _CountingHandler()
        bus.subscribe(HandlerFailed, handler)
        await bus.publish(IntentRaised(intent=object()))
        expect_equal(len(handler.calls), 0, "不同事件类型不应触发 HandlerFailed 订阅者")


class _TestEventBusSubscribeReturnsIsNotRequired:
    @staticmethod
    def test_handler_count_zero_by_default() -> None:
        bus = EventBus()
        expect_equal(bus.subscriber_count(HandlerFailed), 0, "新建 EventBus 应无订阅者")


__all__ = [
    "TestEventBusDispatch",
    "TestEventBusPublish",
    "TestEventBusSubscribe",
    "TestEventBusSubscribeReturnsIsNotRequired",
    "TestEventBusTypeIsolation",
]

# pytest.ini 的 python_classes = Test* 要求顶层 Test 前缀;
# 下划线私有类用同义别名暴露给 pytest 收集。
TestEventBusSubscribe = _TestEventBusSubscribe
TestEventBusPublish = _TestEventBusPublish
TestEventBusDispatch = _TestEventBusDispatch
TestEventBusTypeIsolation = _TestEventBusTypeIsolation
TestEventBusSubscribeReturnsIsNotRequired = _TestEventBusSubscribeReturnsIsNotRequired
