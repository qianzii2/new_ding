# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Source 抽象 + StubSource.

具体 Source 在 ``adapters.messaging`` 目录下实现.

StubSource 统一走 anyio.streams.memory.MemoryObjectStream (asyncio 后端下等价 Queue).
"""

from __future__ import annotations

import contextlib
import math
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, override

import anyio

from corepkg.contracts.envelope import Envelope, Target

from .logging import get_logger

if TYPE_CHECKING:
    from anyio.abc import TaskGroup
    from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream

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

    统一走 anyio MemoryObjectStream (asyncio 后端下等价 asyncio.Queue).

    Args:
        name: source 名称.
        backpressure: backpressure 策略, 取值 block/drop/signal.

    Raises:
        ValueError: backpressure 取值非法.
    """

    def __init__(
        self,
        name: str = "stub",
        *,
        backpressure: str = "block",  # "block" | "drop" | "signal"
    ) -> None:
        if backpressure not in {"block", "drop", "signal"}:
            msg = f"backpressure 必须是 block/drop/signal, got {backpressure!r}"
            raise ValueError(
                msg,
            )
        self.name = name
        self._backpressure = backpressure

        # anyio MemoryObjectStream 路径
        self._send_stream: MemoryObjectSendStream[Envelope] | None = None
        self._recv_stream: MemoryObjectReceiveStream[Envelope] | None = None
        self._task_group: TaskGroup | None = None
        # 仅 drop/signal 使用 (block 用无界 buffer, 见 start()).
        self._buffer_size: int = 1024

        self._sinks: dict[Target, StubSink] = {}
        self._default_sink: StubSink | None = None
        self._dispatch: DispatchFn | None = None
        self._running = False
        # backpressure 计数器 (测试断言用)
        self.dropped_count = 0
        self.signal_count = 0

    def enqueue(self, env: Envelope) -> None:
        """把 envelope 推入内部 stream, 下次 loop tick 会被 dispatch.

        Args:
            env: 要投递的 envelope.

        Raises:
            RuntimeError: source 还未 start 时被调用.
        """
        if self._send_stream is None:
            msg = "StubSource 未启动"
            raise RuntimeError(msg)
        try:
            self._send_stream.send_nowait(env)
        except anyio.WouldBlock:
            # 仅 drop/signal 会走到这里: block 用无界 buffer (math.inf), 永不
            # WouldBlock. 同步 enqueue 无法真正阻塞, 所以 drop/signal 都是"满即丢",
            # 区别仅在于记 dropped_count 还是 signal_count.
            if self._backpressure == "drop":
                self.dropped_count += 1
                logger.warning(
                    "StubSource backpressure drop | env_id=%s",
                    env.id,
                )
            else:  # "signal"
                self.signal_count += 1
                logger.warning(
                    "StubSource backpressure signal | env_id=%s",
                    env.id,
                )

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
        # block 策略用无界 buffer (math.inf) 实现"永不丢"语义; drop/signal 用
        # 有界 buffer 触发 WouldBlock 背压计数. set_buffer_size 仅对后两者生效.
        buffer = math.inf if self._backpressure == "block" else self._buffer_size
        self._send_stream, self._recv_stream = anyio.create_memory_object_stream[Envelope](
            buffer
        )
        self._task_group = anyio.create_task_group()
        await self._task_group.__aenter__()
        self._task_group.start_soon(self._consume)

    def set_buffer_size(self, size: int) -> None:
        """测试用, 启动前设置 stream buffer size (仅 drop/signal 策略生效)."""
        self._buffer_size = size

    async def _consume(self) -> None:
        if self._recv_stream is None or self._dispatch is None:
            msg = "StubSource._consume 在 start 前被调用"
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
        if self._task_group is not None:
            # 退出 task group 会取消并等待消费协程, 关闭 stream 后正常结束
            self._task_group.cancel_scope.cancel()
            with contextlib.suppress(anyio.get_cancelled_exc_class()):
                await self._task_group.__aexit__(None, None, None)
            self._task_group = None
        # anyio 流清理
        if self._send_stream is not None:
            await self._send_stream.aclose()
        if self._recv_stream is not None:
            await self._recv_stream.aclose()
        self._send_stream = None
        self._recv_stream = None
        self._dispatch = None

    # 由 Sender 调用: 把"我被发出去"的 Envelope 落到对应 sink
    def deliver_outbound(self, target: Target, env: Envelope) -> None:
        """把 sender 发出的 envelope 投递到对应 sink (用于测试断言)."""
        sink = self._sinks.get(target) or self._default_sink
        if sink is not None:
            sink.push(env)


StubSink = _StubSink
StubSource = _StubSource


__all__ = ["DispatchFn", "Source", "StubSink", "StubSource"]
