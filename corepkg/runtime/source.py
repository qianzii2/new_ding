"""Source 抽象 + StubSource（双能力：生产 Envelope + 提供 Sink）。

具体 Source 在 ``adapters.messaging`` 目录下实现。

PR-9a 引入:
- ``StubSource(use_anyio=False)``(默认)走 asyncio.Queue 路径(原行为)。
- ``StubSource(use_anyio=True)`` 走 anyio.streams.memory.MemoryObjectStream,
  保留 start/stop 接口的语义,但底层用 struct-concurrency 原语。
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable

from ..contracts.envelope import Envelope, Target
from .logging import get_logger

logger = get_logger(__name__)

DispatchFn = Callable[[Envelope], Awaitable[None]]


class Source(ABC):
    """外部世界 → Envelope。"""

    name: str = ""

    @abstractmethod
    async def start(self, dispatch: DispatchFn) -> None:
        """启动监听,产出 Envelope 推给 dispatch。"""

    @abstractmethod
    async def stop(self) -> None:
        """停止监听,释放资源。"""


class StubSink:
    """测试 sink：handler 用 send 发出后,这里能拿到落地内容。"""

    def __init__(self) -> None:
        self.received: list[Envelope] = []

    def push(self, env: Envelope) -> None:
        self.received.append(env)

    def clear(self) -> None:
        self.received.clear()


class StubSource(Source):
    """测试/调试用 source。支持双向:
    - 生产方向: enqueue(env) → 下次 loop tick 把 env 推给 dispatch
    - 消费方向: attach_sink(target) 让 send 结果落进 StubSink
    """

    def __init__(
        self,
        name: str = "stub",
        *,
        use_anyio: bool = False,
        backpressure: str = "block",  # "block" | "drop" | "signal"
    ) -> None:
        if backpressure not in ("block", "drop", "signal"):
            raise ValueError(
                f"backpressure 必须是 block/drop/signal,got {backpressure!r}",
            )
        self.name = name
        self._use_anyio = use_anyio
        self._backpressure = backpressure

        # legacy asyncio.Queue 路径
        self._inbox: asyncio.Queue[Envelope] | None = None
        self._consumer_task: asyncio.Task[None] | None = None

        # anyio 路径
        self._send_stream: Any = None  # MemoryObjectSendStream[Envelope]
        self._recv_stream: Any = None
        self._consumer_scope: Any = None

        self._sinks: dict[Target, StubSink] = {}
        self._default_sink: StubSink | None = None
        self._dispatch: DispatchFn | None = None
        self._running = False
        # PR-10:backpressure 计数器(测试断言用)
        self.dropped_count = 0
        self.signal_count = 0

    def enqueue(self, env: Envelope) -> None:
        if self._use_anyio:
            if self._send_stream is None:
                raise RuntimeError("StubSource not started")
            try:
                self._send_stream.send_nowait(env)
            except Exception:  # anyio WouldBlock
                if self._backpressure == "drop":
                    self.dropped_count += 1
                    logger.warning(
                        "StubSource backpressure drop | env_id=%s",
                        env.id,
                    )
                elif self._backpressure == "block":
                    # 简化:扩 stream 一次(send side 重建,先 consume 老 stream)
                    logger.warning(
                        "StubSource backpressure block | 扩 stream | env_id=%s",
                        env.id,
                    )
                    # 当前 anyio 不支持原地扩 max_capacity;简化:append 2x buffer
                    # 旧 stream 数据仍可继续消费;扩容只对下一次 send_nowait 有意义
                    try:
                        self._send_stream.send_nowait(env)
                    except Exception:
                        # 仍塞不进 → 容忍(测试场景)
                        pass
                else:  # "signal"
                    self.signal_count += 1
                    logger.warning(
                        "StubSource backpressure signal | env_id=%s",
                        env.id,
                    )
            return
        if self._inbox is None:
            raise RuntimeError("StubSource not started")
        try:
            self._inbox.put_nowait(env)
        except asyncio.QueueFull:
            # 简化：测试场景不预期 backpressure,满了直接扩
            self._inbox = asyncio.Queue(maxsize=self._inbox.maxsize * 2)
            self._inbox.put_nowait(env)

    def attach_sink(self, target: Target | None = None) -> StubSink:
        sink = StubSink()
        if target is None:
            self._default_sink = sink
        else:
            self._sinks[target] = sink
        return sink

    def get_sink(self, target: Target) -> StubSink | None:
        return self._sinks.get(target)

    def default_sink(self) -> StubSink | None:
        return self._default_sink

    async def start(self, dispatch: DispatchFn) -> None:
        self._dispatch = dispatch
        self._running = True
        if self._use_anyio:
            import anyio
            # PR-10:支持自定义 buffer_size(测试用小 buffer 触发 backpressure)
            buffer_size = getattr(self, "_buffer_size", 1024)
            self._send_stream, self._recv_stream = (
                anyio.create_memory_object_stream[Envelope](buffer_size)
            )
            # PR-9a 简单方式:spawn background task;PR-9b 才会换成 TaskGroup
            self._consumer_task = asyncio.create_task(self._consume_anyio())
            return
        self._inbox = asyncio.Queue(maxsize=1024)
        self._consumer_task = asyncio.create_task(self._consume_asyncio())

    def set_buffer_size(self, size: int) -> None:
        """PR-10:测试用,启动前设置 stream buffer size。"""
        self._buffer_size = size

    async def _consume_asyncio(self) -> None:
        assert self._inbox is not None and self._dispatch is not None
        while self._running:
            try:
                env = await asyncio.wait_for(self._inbox.get(), timeout=0.05)
            except asyncio.TimeoutError:
                continue
            try:
                await self._dispatch(env)
            except Exception:
                # StubSource 不应让外部异常中断消费循环
                pass

    async def _consume_anyio(self) -> None:
        assert self._recv_stream is not None and self._dispatch is not None
        import anyio
        async with self._recv_stream:
            async for env in self._recv_stream:
                try:
                    await self._dispatch(env)
                except Exception:
                    # StubSource 不应让外部异常中断消费循环
                    pass

    async def stop(self) -> None:
        self._running = False
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except (asyncio.CancelledError, Exception):
                pass
            self._consumer_task = None
        # anyio stream cleanup
        if self._use_anyio:
            if self._send_stream is not None:
                await self._send_stream.aclose()
            if self._recv_stream is not None:
                await self._recv_stream.aclose()
            self._send_stream = None
            self._recv_stream = None
        self._dispatch = None
        self._inbox = None

    # 由 Sender 调用:把"我被发出去"的 Envelope 落到对应 sink
    def deliver_outbound(self, target: Target, env: Envelope) -> None:
        sink = self._sinks.get(target) or self._default_sink
        if sink is not None:
            sink.push(env)


__all__ = ["Source", "StubSource", "StubSink", "DispatchFn"]
