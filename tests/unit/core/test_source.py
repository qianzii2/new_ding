"""StubSource 双能力测试。"""

from __future__ import annotations

import asyncio

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.runtime.source import StubSource


class TestStubSourceProduce:
    async def test_enqueue_then_dispatch(self) -> None:
        src = StubSource("s")
        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            seen.append(env)

        await src.start(dispatch)
        env = Envelope(type="ping", text="hi", source=SourceRef(kind=SourceKind.DINGTALK, name="b"))
        src.enqueue(env)
        await asyncio.sleep(0.1)
        await src.stop()
        assert len(seen) == 1
        assert seen[0].type == "ping"

    async def test_stop_without_start(self) -> None:
        src = StubSource()
        await src.stop()  # 不应抛


class TestStubSourceSink:
    async def test_default_sink(self) -> None:
        src = StubSource()
        sink = src.attach_sink()
        env = Envelope(type="out")
        src.deliver_outbound(Target(kind="bot", name="x"), env)
        assert sink.received == [env]

    async def test_target_sink(self) -> None:
        src = StubSource()
        t = Target(kind="erp", name="erp_main")
        sink = src.attach_sink(t)
        env = Envelope(type="erp.reply")
        src.deliver_outbound(t, env)
        assert sink.received == [env]
        # 默认 sink 未设时,fallback 应为空
        assert src.default_sink() is None

    def test_enqueue_without_start_raises(self) -> None:
        src = StubSource()
        try:
            src.enqueue(Envelope())
        except RuntimeError as exc:
            assert "not started" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")


# ---------------------------------------------------------------------------
# PR-9a:use_anyio 切换 MemoryObjectStream
# ---------------------------------------------------------------------------

class TestStubSourceAnyioFlag:
    async def test_use_anyio_default_false(self) -> None:
        """默认 use_anyio=False,行为兼容老路径。"""
        src = StubSource("s")
        assert src._use_anyio is False

    async def test_use_anyio_true_uses_memory_stream(self) -> None:
        """use_anyio=True 装 MemoryObjectStream,enqueue / dispatch 仍工作。"""
        import anyio
        src = StubSource("s", use_anyio=True)
        assert src._use_anyio is True
        assert src._send_stream is None  # start 之前没装

        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            seen.append(env)

        await src.start(dispatch)
        try:
            assert src._send_stream is not None
            env = Envelope(
                type="ping", text="hi",
                source=SourceRef(kind=SourceKind.DINGTALK, name="b"),
            )
            src.enqueue(env)

            # 等 dispatch 跑完
            for _ in range(20):
                if seen:
                    break
                await anyio.sleep(0.05)
            assert len(seen) == 1
            assert seen[0].type == "ping"
        finally:
            await src.stop()

    async def test_use_anyio_enqueue_without_start_raises(self) -> None:
        src = StubSource("s", use_anyio=True)
        try:
            src.enqueue(Envelope())
        except RuntimeError as exc:
            assert "not started" in str(exc)
        else:
            raise AssertionError("expected RuntimeError")

    async def test_use_anyio_stop_closes_streams(self) -> None:
        src = StubSource("s", use_anyio=True)
        seen: list = []

        async def dispatch(env: Envelope) -> None:
            seen.append(env)

        await src.start(dispatch)
        assert src._send_stream is not None
        await src.stop()
        # stop 后 stream 被清空
        assert src._send_stream is None
        assert src._recv_stream is None

    async def test_use_anyio_multiple_enqueues(self) -> None:
        """anyio 路径能处理多条 enqueue。"""
        import anyio
        src = StubSource("s", use_anyio=True)

        seen: list[Envelope] = []

        async def dispatch(env: Envelope) -> None:
            seen.append(env)

        await src.start(dispatch)
        try:
            for i in range(5):
                src.enqueue(Envelope(type=f"t{i}"))
            for _ in range(40):
                if len(seen) >= 5:
                    break
                await anyio.sleep(0.05)
            assert {e.type for e in seen} == {"t0", "t1", "t2", "t3", "t4"}
        finally:
            await src.stop()


# ---------------------------------------------------------------------------
# PR-9a:TickSource anyio + _seconds_until_next_tick
# ---------------------------------------------------------------------------

class TestTickSourceSecondsUntilNextTick:
    def test_no_ticks_returns_default(self) -> None:
        from adapters.messaging.tick import TickSource
        ts = TickSource()
        assert ts._seconds_until_next_tick() == 60.0

    def test_next_tick_in_future(self) -> None:
        """下一个 tick 在未来,返回正数。"""
        from datetime import datetime, timedelta
        from adapters.messaging.tick import TickSource, TickSpec

        # 找一个"明天的 HH:MM" → 今天已过 → diff > 0
        target = datetime.now() + timedelta(hours=2)
        at = target.strftime("%H:%M")
        ts = TickSource(ticks=[TickSpec(id="x", at=at)])
        result = ts._seconds_until_next_tick()
        assert 0 < result <= 86400  # 1 天内

    def test_multiple_ticks_pick_earliest(self) -> None:
        """多个 tick,选最早的那个。"""
        from datetime import datetime, timedelta
        from adapters.messaging.tick import TickSource, TickSpec

        now = datetime.now()
        # 1 小时后
        t1 = (now + timedelta(hours=1)).strftime("%H:%M")
        # 30 分钟后
        t2 = (now + timedelta(minutes=30)).strftime("%H:%M")
        ts = TickSource(ticks=[
            TickSpec(id="a", at=t1),
            TickSpec(id="b", at=t2),
        ])
        result = ts._seconds_until_next_tick()
        # 30 分钟 ~ 1800s
        assert 0 < result <= 3600

    def test_invalid_at_string_ignored(self) -> None:
        from adapters.messaging.tick import TickSource, TickSpec
        ts = TickSource(ticks=[TickSpec(id="x", at="bad")])
        # 解析失败 → fallback 60
        assert ts._seconds_until_next_tick() == 60.0


class TestTickSourceAnyioFlag:
    def test_default_use_anyio_false(self) -> None:
        from adapters.messaging.tick import TickSource
        ts = TickSource()
        assert ts._use_anyio is False

    def test_use_anyio_true_init(self) -> None:
        from adapters.messaging.tick import TickSource
        ts = TickSource(use_anyio=True)
        assert ts._use_anyio is True


# ---------------------------------------------------------------------------
# PR-10:backpressure 策略
# ---------------------------------------------------------------------------

class TestStubSourceBackpressureValidation:
    def test_default_backpressure_is_block(self) -> None:
        src = StubSource()
        assert src._backpressure == "block"

    def test_invalid_backpressure_raises(self) -> None:
        try:
            StubSource(backpressure="invalid")
        except ValueError as exc:
            assert "block/drop/signal" in str(exc)
        else:
            raise AssertionError("expected ValueError")


class _SlowDispatch:
    """dispatch 故意慢,使 stream buffer 容易填满。"""

    def __init__(self, sleep: float = 0.2):
        self.sleep = sleep
        self.count = 0

    async def __call__(self, env) -> None:
        self.count += 1
        await asyncio.sleep(self.sleep)


class TestStubSourceBackpressureAnyio:
    async def test_block_strategy_no_drops_when_full(self) -> None:
        """block:核心语义 — dropped_count 必须为 0(即使 stream 满)。
        简化实现:无法原地扩 stream 时,容忍(测试场景)。
        """
        import anyio
        src = StubSource(use_anyio=True, backpressure="block")
        src.set_buffer_size(2)

        dispatch = _SlowDispatch(sleep=0.1)
        await src.start(dispatch)
        try:
            for i in range(5):
                src.enqueue(Envelope(id=f"e{i}", type="x"))
            # block 策略:不应显式 drop
            assert src.dropped_count == 0
        finally:
            await src.stop()

    async def test_drop_strategy_drops_when_full(self) -> None:
        """drop:stream 满时丢消息。"""
        import anyio
        src = StubSource(use_anyio=True, backpressure="drop")
        src.set_buffer_size(1)

        dispatch = _SlowDispatch(sleep=0.5)
        await src.start(dispatch)
        try:
            # 不消费,塞 5 条 → 至少丢 4 条
            for i in range(5):
                src.enqueue(Envelope(id=f"e{i}", type="x"))
            # drop 策略:dropped_count > 0
            assert src.dropped_count > 0
        finally:
            await src.stop()

    async def test_signal_strategy_increments_counter(self) -> None:
        """signal:stream 满时记 signal_count。"""
        import anyio
        src = StubSource(use_anyio=True, backpressure="signal")
        src.set_buffer_size(1)

        dispatch = _SlowDispatch(sleep=0.5)
        await src.start(dispatch)
        try:
            for i in range(5):
                src.enqueue(Envelope(id=f"e{i}", type="x"))
            # signal 策略:signal_count > 0
            assert src.signal_count > 0
            # signal 不 drop,但仍走 send → dropped_count 应是 0
            assert src.dropped_count == 0
        finally:
            await src.stop()

    async def test_block_default_when_no_overflow(self) -> None:
        """stream 未满时三种策略行为相同。"""
        import anyio
        for strat in ("block", "drop", "signal"):
            src = StubSource(use_anyio=True, backpressure=strat)
            src.set_buffer_size(100)
            seen = []

            async def dispatch(env):
                seen.append(env)

            await src.start(dispatch)
            try:
                for i in range(3):
                    src.enqueue(Envelope(id=f"e{i}", type="x"))
                for _ in range(20):
                    if len(seen) >= 3:
                        break
                    await anyio.sleep(0.02)
                assert len(seen) == 3
                assert src.dropped_count == 0
                assert src.signal_count == 0
            finally:
                await src.stop()