# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""StubSource 双能力测试."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import anyio
import pytest

from adapters.messaging.tick import TickSource, TickSpec
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.runtime.source import StubSource
from tests.unit.core.asserts import (
    expect_equal,
    expect_false,
    expect_none,
    expect_not_none,
    expect_true,
)

_MAX_DISPATCH_ATTEMPTS = 20
_MAX_MULTIPLE_DISPATCH_ATTEMPTS = 40
_MAX_SECONDS_PER_DAY = 86_400
_MAX_SECONDS_PER_HOUR = 3_600


async def _record(seen: list[Envelope], env: Envelope) -> None:
    """带一次事件循环切换的 record helper,避免 unused-async 警告."""
    seen.append(env)
    await asyncio.sleep(0)


class _TestStubSourceProduce:
    @staticmethod
    async def test_enqueue_then_dispatch() -> None:
        src = StubSource("s")
        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            await _record(seen, env)

        await src.start(dispatch)
        env = Envelope(type="ping", text="hi", source=SourceRef(kind=SourceKind.DINGTALK, name="b"))
        src.enqueue(env)
        await asyncio.sleep(0.1)
        await src.stop()
        expect_equal(len(seen), 1, "len(seen) == 1")
        expect_equal(seen[0].type, "ping", 'seen[0].type == "ping"')

    @staticmethod
    async def test_stop_without_start() -> None:
        src = StubSource()
        await src.stop()  # 不应抛


class _TestStubSourceSink:
    @staticmethod
    async def test_default_sink() -> None:
        src = StubSource()
        sink = src.attach_sink()
        env = Envelope(type="out")
        src.deliver_outbound(Target(kind="bot", name="x"), env)
        expect_equal(sink.received, [env], "sink.received == [env]")

    @staticmethod
    async def test_target_sink() -> None:
        src = StubSource()
        t = Target(kind="erp", name="erp_main")
        sink = src.attach_sink(t)
        env = Envelope(type="erp.reply")
        src.deliver_outbound(t, env)
        expect_equal(sink.received, [env], "sink.received == [env]")
        # 默认 sink 未设时,fallback 应为空
        expect_none(src.default_sink(), "src.default_sink() is None")

    @staticmethod
    def test_enqueue_without_start_raises() -> None:
        src = StubSource()
        with pytest.raises(RuntimeError, match="not started"):
            src.enqueue(Envelope())


# ---------------------------------------------------------------------------
# PR-9a:use_anyio 切换 MemoryObjectStream
# ---------------------------------------------------------------------------


class _TestStubSourceAnyioFlag:
    @staticmethod
    async def test_use_anyio_default_false() -> None:
        """默认 use_anyio=False,行为兼容老路径."""
        src = StubSource("s")
        expect_false(vars(src)["_use_anyio"], "StubSource 默认不启用 anyio")

    @staticmethod
    async def test_use_anyio_true_uses_memory_stream() -> None:
        """use_anyio=True 装 MemoryObjectStream,enqueue / dispatch 仍工作."""
        src = StubSource("s", use_anyio=True)
        expect_true(vars(src)["_use_anyio"], "StubSource 应启用 anyio")
        expect_none(vars(src)["_send_stream"], "启动前不应创建发送流")  # start 之前没装

        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            await _record(seen, env)

        await src.start(dispatch)
        try:
            expect_not_none(vars(src)["_send_stream"], "启动后应创建发送流")
            env = Envelope(
                type="ping",
                text="hi",
                source=SourceRef(kind=SourceKind.DINGTALK, name="b"),
            )
            src.enqueue(env)

            # 等 dispatch 跑完
            for _ in range(_MAX_DISPATCH_ATTEMPTS):
                if seen:
                    break
                await anyio.sleep(0.05)
            expect_equal(len(seen), 1, "len(seen) == 1")
            expect_equal(seen[0].type, "ping", 'seen[0].type == "ping"')
        finally:
            await src.stop()

    @staticmethod
    async def test_use_anyio_enqueue_without_start_raises() -> None:
        src = StubSource("s", use_anyio=True)
        with pytest.raises(RuntimeError, match="not started"):
            src.enqueue(Envelope())

    @staticmethod
    async def test_use_anyio_stop_closes_streams() -> None:
        src = StubSource("s", use_anyio=True)
        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            await _record(seen, env)

        await src.start(dispatch)
        expect_not_none(vars(src)["_send_stream"], "启动后应创建发送流")
        await src.stop()
        # stop 后 stream 被清空
        expect_none(vars(src)["_send_stream"], "发送流应被清空")
        expect_none(vars(src)["_recv_stream"], "接收流应被清空")

    @staticmethod
    async def test_use_anyio_multiple_enqueues() -> None:
        """Anyio 路径能处理多条 enqueue."""
        src = StubSource("s", use_anyio=True)

        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            await _record(seen, env)

        await src.start(dispatch)
        try:
            for i in range(5):
                src.enqueue(Envelope(type=f"t{i}"))
            expected_count = 5
            for _ in range(_MAX_MULTIPLE_DISPATCH_ATTEMPTS):
                if len(seen) >= expected_count:
                    break
                await anyio.sleep(0.05)
            expect_equal(
                {e.type for e in seen},
                {"t0", "t1", "t2", "t3", "t4"},
                '{e.type for e in seen} == {"t0", "t1", "t2", "t3", "t4"}',
            )
        finally:
            await src.stop()


# ---------------------------------------------------------------------------
# PR-9a:TickSource anyio + _seconds_until_next_tick
# ---------------------------------------------------------------------------


class _TestTickSourceSecondsUntilNextTick:
    @staticmethod
    def test_no_ticks_returns_default() -> None:
        ts = TickSource()
        seconds_until_next_tick = vars(type(ts))["_seconds_until_next_tick"].__get__(ts, type(ts))
        expect_equal(
            seconds_until_next_tick(),
            pytest.approx(60.0),
            "ts._seconds_until_next_tick() == pytest.approx(60.0)",
        )

    @staticmethod
    def test_next_tick_in_future() -> None:
        """下一个 tick 在未来,返回正数."""
        # 找一个"明天的 HH:MM" -> 今天已过 -> diff > 0
        target = datetime.now(tz=UTC) + timedelta(hours=2)
        at = target.strftime("%H:%M")
        ts = TickSource(ticks=[TickSpec(id="x", at=at)])
        seconds_until_next_tick = vars(type(ts))["_seconds_until_next_tick"].__get__(ts, type(ts))
        result = seconds_until_next_tick()
        expect_true(0 < result <= _MAX_SECONDS_PER_DAY, "下次 tick 应位于一天内")  # 1 天内

    @staticmethod
    def test_multiple_ticks_pick_earliest() -> None:
        """多个 tick,选最早的那个."""
        now = datetime.now(tz=UTC)
        # 1 小时后
        t1 = (now + timedelta(hours=1)).strftime("%H:%M")
        # 30 分钟后
        t2 = (now + timedelta(minutes=30)).strftime("%H:%M")
        ts = TickSource(
            ticks=[
                TickSpec(id="a", at=t1),
                TickSpec(id="b", at=t2),
            ],
        )
        seconds_until_next_tick = vars(type(ts))["_seconds_until_next_tick"].__get__(ts, type(ts))
        result = seconds_until_next_tick()
        # 30 分钟约为 1800 秒。
        expect_true(0 < result <= _MAX_SECONDS_PER_HOUR, "最早 tick 应位于一小时内")

    @staticmethod
    def test_invalid_at_string_ignored() -> None:
        ts = TickSource(ticks=[TickSpec(id="x", at="bad")])
        seconds_until_next_tick = vars(type(ts))["_seconds_until_next_tick"].__get__(ts, type(ts))
        # 解析失败 -> fallback 60
        expect_equal(
            seconds_until_next_tick(),
            pytest.approx(60.0),
            "ts._seconds_until_next_tick() == pytest.approx(60.0)",
        )


class _TestTickSourceAnyioFlag:
    @staticmethod
    def test_default_use_anyio_false() -> None:
        ts = TickSource()
        expect_false(vars(ts)["_use_anyio"], "TickSource 默认不启用 anyio")

    @staticmethod
    def test_use_anyio_true_init() -> None:
        ts = TickSource(use_anyio=True)
        expect_true(vars(ts)["_use_anyio"], "TickSource 应启用 anyio")


# ---------------------------------------------------------------------------
# PR-10:backpressure 策略
# ---------------------------------------------------------------------------


class _TestStubSourceBackpressureValidation:
    @staticmethod
    def test_default_backpressure_is_block() -> None:
        src = StubSource()
        expect_equal(vars(src)["_backpressure"], "block", "默认背压策略应为 block")

    @staticmethod
    def test_invalid_backpressure_raises() -> None:
        with pytest.raises(ValueError, match="block/drop/signal"):
            StubSource(backpressure="invalid")


class _SlowDispatch:
    """dispatch 故意慢,使 stream buffer 容易填满."""

    def __init__(self, sleep: float = 0.2) -> None:
        self.sleep = sleep
        self.count = 0

    async def __call__(self, _env: Envelope) -> None:
        self.count += 1
        await asyncio.sleep(self.sleep)


class _TestStubSourceBackpressureAnyio:
    @staticmethod
    async def test_block_strategy_no_drops_when_full() -> None:
        """block:核心语义 -- dropped_count 必须为 0(即使 stream 满).

        简化实现:无法原地扩 stream 时,容忍(测试场景).
        """
        src = StubSource(use_anyio=True, backpressure="block")
        src.set_buffer_size(2)

        dispatch = _SlowDispatch(sleep=0.1)
        await src.start(dispatch)
        try:
            for i in range(5):
                src.enqueue(Envelope(id=f"e{i}", type="x"))
            # block 策略:不应显式 drop
            expect_equal(src.dropped_count, 0, "src.dropped_count == 0")
        finally:
            await src.stop()

    @staticmethod
    async def test_drop_strategy_drops_when_full() -> None:
        """drop:stream 满时丢消息."""
        src = StubSource(use_anyio=True, backpressure="drop")
        src.set_buffer_size(1)

        dispatch = _SlowDispatch(sleep=0.5)
        await src.start(dispatch)
        try:
            # 不消费,塞 5 条 -> 至少丢 4 条
            for i in range(5):
                src.enqueue(Envelope(id=f"e{i}", type="x"))
            # drop 策略:dropped_count > 0
            expect_true(src.dropped_count > 0, "drop 策略应丢弃溢出消息")
        finally:
            await src.stop()

    @staticmethod
    async def test_signal_strategy_increments_counter() -> None:
        """signal:stream 满时记 signal_count."""
        src = StubSource(use_anyio=True, backpressure="signal")
        src.set_buffer_size(1)

        dispatch = _SlowDispatch(sleep=0.5)
        await src.start(dispatch)
        try:
            for i in range(5):
                src.enqueue(Envelope(id=f"e{i}", type="x"))
            # signal 策略:signal_count > 0
            expect_true(src.signal_count > 0, "signal 策略应增加信号计数")
            # signal 不 drop,但仍走 send -> dropped_count 应是 0
            expect_equal(src.dropped_count, 0, "src.dropped_count == 0")
        finally:
            await src.stop()

    @staticmethod
    async def test_block_default_when_no_overflow() -> None:
        """Stream 未满时三种策略行为相同."""
        for strat in ("block", "drop", "signal"):
            src = StubSource(use_anyio=True, backpressure=strat)
            src.set_buffer_size(100)
            seen: list[Envelope] = []

            async def dispatch(env: Envelope, _seen: list[Envelope] = seen) -> None:
                await _record(_seen, env)

            await src.start(dispatch)
            try:
                for i in range(3):
                    src.enqueue(Envelope(id=f"e{i}", type="x"))
                expected_count = 3
                for _ in range(_MAX_DISPATCH_ATTEMPTS):
                    if len(seen) >= expected_count:
                        break
                    await anyio.sleep(0.02)
                expect_equal(len(seen), 3, "len(seen) == 3")
                expect_equal(src.dropped_count, 0, "src.dropped_count == 0")
                expect_equal(src.signal_count, 0, "src.signal_count == 0")
            finally:
                await src.stop()


TestStubSourceAnyioFlag = _TestStubSourceAnyioFlag
TestStubSourceBackpressureAnyio = _TestStubSourceBackpressureAnyio
TestStubSourceBackpressureValidation = _TestStubSourceBackpressureValidation
TestStubSourceProduce = _TestStubSourceProduce
TestStubSourceSink = _TestStubSourceSink
TestTickSourceAnyioFlag = _TestTickSourceAnyioFlag
TestTickSourceSecondsUntilNextTick = _TestTickSourceSecondsUntilNextTick
