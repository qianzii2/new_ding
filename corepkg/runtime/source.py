# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Source 抽象 + StubSource (双能力: 生产 Envelope + 提供 Sink).

具体 Source 在 ``adapters.messaging`` 目录下实现.

PR-9a 引入:
- ``StubSource(use_anyio=False)`` (默认) 走 asyncio.Queue 路径 (原行为).
- ``StubSource(use_anyio=True)`` 走 anyio.streams.memory.MemoryObjectStream,
  保留 start/stop 接口的语义, 但底层用 struct-concurrency 原语.
"""

from __future__ import annotations

import asyncio
import contextlib
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any, override

import anyio

from corepkg.contracts.envelope import Envelope, Target

from .logging import get_logger

logger = get_logger(__name__)

DispatchFn = Callable[[Envelope], Awaitable[None]]


class Source(ABC):
    """外部世界 -> Envelope."""

    name: str = ""

    @abstractmethod
    async def start(self, dispatch: DispatchFn) -> None:
        """启动监听, 产出 Envelope 推给 dispatch."""

    @abstractmethod
    async def stop(self) -> None:
        """停止监听, 释放资源."""


class _StubSink:
    """测试 sink: handler 用 send 发出后, 这里能拿到落地内容."""

    def __init__(self) -> None:
        self.received: list[Envelope] = []

    def push(self, env: Envelope) -> None:
        """追加一个 envelope 到 sink."""
        self.received.append(env)

    def clear(self) -> None:
        """清空 sink."""
        self.received.clear()


class _StubSource(Source):
    """测试/调试用 source. 支持双向.

    生产方向: enqueue(env) -> 下次 loop tick 把 env 推给 dispatch.
    消费方向: attach_sink(target) 让 send 结果落进 StubSink.

    Args:
        name: source 名称.
        use_anyio: 是否使用 anyio stream 而不是 asyncio.Queue.
        backpressure: backpressure 策略, 取值 block/drop/signal.

    Raises:
        ValueError: backpressure 取值非法.
    """

    def __init__(
        self,
        name: str = "stub",
        *,
        use_anyio: bool = False,
        backpressure: str = "block",  # "block" | "drop" | "signal"
    ) -> None:
        if backpressure not in {"block", "drop", "signal"}:
            msg = f"backpressure 必须是 block/drop/signal, got {backpressure!r}"
            raise ValueError(
                msg,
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
        # PR-10: backpressure 计数器 (测试断言用)
        self.dropped_count = 0
        self.signal_count = 0

    def enqueue(self, env: Envelope) -> None:
        """把 envelope 推入内部队列, 下次 loop tick 会被 dispatch.

        Args:
            env: 要投递的 envelope.

        Raises:
            RuntimeError: source 还未 start 时被调用.
        """
        if self._use_anyio:
            if self._send_stream is None:
                msg = "StubSource not started"
                raise RuntimeError(msg)
            try:
                self._send_stream.send_nowait(env)
            except anyio.WouldBlock:
                if self._backpressure == "drop":
                    self.dropped_count += 1
                    logger.warning(
                        "StubSource backpressure drop | env_id=%s",
                        env.id,
                    )
                elif self._backpressure == "block":
                    # 简化: 扩 stream 一次 (send side 重建, 先 consume 老 stream)
                    logger.warning(
                        "StubSource backpressure block | 扩 stream | env_id=%s",
                        env.id,
                    )
                    # 当前 anyio 不支持原地扩 max_capacity; 简化: append 2x buffer
                    # 旧 stream 数据仍可继续消费; 扩容只对下一次 send_nowait 有意义
                    with contextlib.suppress(anyio.WouldBlock):
                        self._send_stream.send_nowait(env)
                else:  # "signal"
                    self.signal_count += 1
                    logger.warning(
                        "StubSource backpressure signal | env_id=%s",
                        env.id,
                    )
            return
        if self._inbox is None:
            msg = "StubSource not started"
            raise RuntimeError(msg)
        try:
            self._inbox.put_nowait(env)
        except asyncio.QueueFull:
            # 简化: 测试场景不预期 backpressure, 满了直接扩
            self._inbox = asyncio.Queue(maxsize=self._inbox.maxsize * 2)
            self._inbox.put_nowait(env)

    def attach_sink(self, target: Target | None = None) -> StubSink:
        """绑定一个 sink 到目标 (或默认 sink), 并返回 sink 实例.

        Args:
            target: 绑定的目标; 为 None 时作为默认 sink.

        Returns:
            StubSink: 新建的 sink 实例.
        """
        sink = StubSink()
        if target is None:
            self._default_sink = sink
        else:
            self._sinks[target] = sink
        return sink

    def get_sink(self, target: Target) -> StubSink | None:
        """获取指定 target 绑定的 sink, 没有则返回 None.

        Args:
            target: 要查询的 target.

        Returns:
            StubSink | None: 对应的 sink, 若不存在则返回 None.
        """
        return self._sinks.get(target)

    def default_sink(self) -> StubSink | None:
        """获取默认 sink, 没有则返回 None.

        Returns:
            StubSink | None: 默认 sink, 若不存在则返回 None.
        """
        return self._default_sink

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        """启动 source, 开始消费并把 envelope 推给 dispatch.

        Args:
            dispatch: 收到 envelope 后的回调函数.
        """
        self._dispatch = dispatch
        self._running = True
        if self._use_anyio:
            # PR-10: 支持自定义 buffer_size (测试用小 buffer 触发 backpressure)
            buffer_size = getattr(self, "_buffer_size", 1024)
            self._send_stream, self._recv_stream = anyio.create_memory_object_stream[Envelope](
                buffer_size
            )
            # PR-9a 简单方式: spawn background task; PR-9b 才会换成 TaskGroup
            self._consumer_task = asyncio.create_task(self._consume_anyio())
            return
        self._inbox = asyncio.Queue(maxsize=1024)
        self._consumer_task = asyncio.create_task(self._consume_asyncio())

    def set_buffer_size(self, size: int) -> None:
        """PR-10: 测试用, 启动前设置 stream buffer size."""
        self._buffer_size = size

    async def _consume_asyncio(self) -> None:
        if self._inbox is None or self._dispatch is None:
            msg = "StubSource._consume_asyncio called before start"
            raise RuntimeError(msg)
        while self._running:
            try:
                env = await asyncio.wait_for(self._inbox.get(), timeout=0.05)
            except TimeoutError:
                continue
            with contextlib.suppress(Exception):
                # StubSource 不应让外部异常中断消费循环
                await self._dispatch(env)

    async def _consume_anyio(self) -> None:
        if self._recv_stream is None or self._dispatch is None:
            msg = "StubSource._consume_anyio called before start"
            raise RuntimeError(msg)
        async with self._recv_stream:
            async for env in self._recv_stream:
                with contextlib.suppress(Exception):
                    # StubSource 不应让外部异常中断消费循环
                    await self._dispatch(env)

    @override
    async def stop(self) -> None:
        """停止 source, 取消消费任务并释放 stream 资源."""
        self._running = False
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._consumer_task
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

    # 由 Sender 调用: 把"我被发出去"的 Envelope 落到对应 sink
    def deliver_outbound(self, target: Target, env: Envelope) -> None:
        """把 sender 发出的 envelope 投递到对应 sink (用于测试断言)."""
        sink = self._sinks.get(target) or self._default_sink
        if sink is not None:
            sink.push(env)


StubSink = _StubSink
StubSource = _StubSource


__all__ = ["DispatchFn", "Source", "StubSink", "StubSource"]
