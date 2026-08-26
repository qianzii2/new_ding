# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EventBus - 进程内事件总线.

- subscribe(event_type, handler) 注册订阅.
- publish(event) 同步等待所有订阅者完成.
- dispatch(event) fire-and-forget,给生产侧用.
- 失败隔离:每个订阅者独立 try/except,不会传染.
- Subscription 返回值可调用 unsubscribe() 取消订阅.

生命周期: 使用 dispatch (fire-and-forget) 前必须 ``await bus.start()``,
它会启动一个"宿主 task"承载后台 task group 派发任务; ``await bus.stop()``
会发停止信号并等待宿主 task 结束 (取消所有未完成的派发任务).
仅用 ``publish`` 时无需 start.

注意:事件类型(如 HandlerFailed,IntentRaised)定义在同目录的 events.py 中.
两个文件职责分明:event.py 是总线,events.py 是事件类型定义.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, TypeVar


from .logging import get_logger

E = TypeVar("E")
Handler = Callable[[E], Coroutine[Any, Any, None]]

logger = get_logger(__name__)


@dataclass
class Subscription:
    """订阅句柄,通过 unsubscribe() 取消订阅..

    示例:
        sub = bus.subscribe(HandlerFailed, my_handler)
        # 稍后...
        sub.unsubscribe()
    """

    _bus: Any  # EventBus 实例,类型标注为 Any 避免循环引用
    _event_type: type
    _handler: Handler

    def unsubscribe(self) -> None:
        """取消订阅,幂等操作(已取消或不存在时不抛异常).."""
        subs = self._bus._subs
        handlers = subs.get(self._event_type, [])
        if self._handler in handlers:
            handlers.remove(self._handler)


class EventBus:
    """进程内事件总线.

    dispatch (fire-and-forget) 需要一个后台 task group 承载. 由于 anyio 的
    TaskGroup / CancelScope 要求 ``__aenter__`` 与 ``__aexit__`` 在同一个 task
    内调用, 而 App.start()/App.stop() 可能在不同 task 触发 (信号处理器、测试),
    这里采用"宿主 task"模式: start() 时 spawn 一个宿主 task, 该 task 内部
    ``async with asyncio.TaskGroup()`` 持有 task group 并等待停止信号;
    stop() 只发信号并 await 宿主 task 结束. 这样 dispatch 不绑定任何调用方 task.

    契约: dispatch 前必须 ``await bus.start()``, 否则抛 RuntimeError (fail-fast,
    不静默丢事件). 仅用 publish 时无需 start.
    """

    def __init__(self) -> None:
        self._subs: dict[type, list[Handler[Any]]] = defaultdict(list)
        self._task_group: asyncio.TaskGroup | None = None
        # 注意: _host_task 类型当前绑定 asyncio.Task (非 anyio 抽象).
        # 原因: anyio 不提供裸后台任务 spawn API, 且 trio 后端的
        # TaskGroup/CancelScope 要求 __aenter__/__aexit__ 在同一 task 内,
        # 而 App.start()/App.stop() 可能跨 task (信号处理器/测试).
        # 若未来切换到 trio 后端, 需将 _host_loop 改为 trio 原生方式.
        self._host_task: asyncio.Task[None] | None = None
        self._stop_signal: asyncio.Event | None = None
        self._ready_event: asyncio.Event | None = None  # host task 就绪信号

    async def start(self) -> None:
        """启动后台派发宿主 task, 供 dispatch 使用.

        幂等: 已 start 后重复调用是 no-op.

        Raises:
            RuntimeError: 宿主 task 在就绪前退出 (启动失败).
        """
        if self._host_task is None:
            self._stop_signal = asyncio.Event()
            self._ready_event = asyncio.Event()
            self._host_task = asyncio.create_task(self._host_loop())
            # 等待宿主 task 建立 task group; 用 Event 替代轮询 (anyio.sleep(0)).
            await self._ready_event.wait()
            if self._task_group is None:
                # 宿主在就绪前退出 (异常或异常返回). 取出异常重新抛出.
                exc = self._host_task.exception()
                msg = "EventBus 宿主 task 在就绪前退出"
                raise RuntimeError(msg) from exc

    async def _host_loop(self) -> None:
        """宿主 task: 持有后台 task group 直到收到停止信号.

        anyio 的 TaskGroup / CancelScope 要求 ``__aenter__`` 与 ``__aexit__``
        在同一 task 内, 而 App.start()/App.stop() 可能跨 task (信号处理器、测试),
        因此需一个独立宿主 task 承载 task group 生命周期.
        asyncio.create_task 是 asyncio 后端下 spawn 长期后台任务的必要手段
        (anyio 不提供裸后台任务 spawn API).
        """
        try:
            async with asyncio.TaskGroup() as tg:
                self._task_group = tg
                # 通知 start() 宿主 task 已就绪
                ready = self._ready_event
                if ready is not None:
                    ready.set()
                stop_signal = self._stop_signal
                if stop_signal is None:
                    return
                await stop_signal.wait()
        finally:
            self._task_group = None

    async def stop(self) -> None:
        """发停止信号并等待宿主 task 结束 (取消并等待未完成的 dispatch 任务).

        幂等: 未 start 时是 no-op; 已 stop 后再次 stop 也是 no-op.
        """
        host = self._host_task
        if host is None:
            return
        self._host_task = None
        if self._stop_signal is not None:
            self._stop_signal.set()
            self._stop_signal = None
        self._ready_event = None  # 清理就绪信号, 与 _stop_signal 对称
        # host 正常退出: 收到 stop_signal 后 task group 取消未完成 dispatch 任务并等待.
        # 若 host 被取消 (CancelledError) 是正常关闭信号, 吞掉; 其它异常记录日志.
        try:
            await host
        except BaseException as exc:
            if not isinstance(exc, asyncio.CancelledError):
                logger.exception("EventBus 宿主 task 退出异常")

    def subscribe(self, event_type: type[E], handler: Handler[E]) -> Subscription:
        """注册事件订阅者.

        重复订阅同一 handler 会去重（返回已有 Subscription），保持幂等性。
        这样调用方可以安全地多次调用 subscribe 而不用担心重复触发。

        Args:
            event_type: 事件类型.
            handler: 处理函数.

        Returns:
            Subscription: 订阅句柄,可调用 unsubscribe() 取消订阅.
        """
        # 去重: 如果 handler 已存在，不重复追加（保持"重复 subscribe 只触发一次"的契约）。
        # 注意: 本实现**不维护引用计数**。重复 subscribe 返回的 Subscription 与首次注册
        # 指向同一份订阅条目，任何一次 unsubscribe 都会移除该 handler（与
        # test_potential_bugs_subscribe 的"一次 unsubscribe 清空"契约一致）。历史上这里
        # 的注释误写成"返回哑 Subscription、unsubscribe 不影响已存在订阅"——那是错的，
        # unsubscribe 会真的 remove。若未来多个独立组件共享同一 handler 且需要独立取消，
        # 必须在此引入引用计数，否则一方取消会破坏另一方的订阅。
        handlers = self._subs[event_type]
        if handler in handlers:
            return Subscription(_bus=self, _event_type=event_type, _handler=handler)
        handlers.append(handler)  # type: ignore[arg-type]
        return Subscription(_bus=self, _event_type=event_type, _handler=handler)

    def subscribe_many(self, mapping: dict[type, list[Handler[Any]]]) -> list[Subscription]:
        """批量注册订阅者.

        Args:
            mapping: 事件类型到处理函数列表的映射.

        Returns:
            list[Subscription]: 订阅句柄列表.
        """
        results = []
        for t, hs in mapping.items():
            results.extend(self.subscribe(t, h) for h in hs)  # type: ignore[arg-type]
        return results

    def subscriber_count(self, event_type: type) -> int:
        """获取订阅者数量.

        Args:
            event_type: 事件类型.

        Returns:
            int: 订阅者数量.
        """
        return len(self._subs[event_type])

    async def publish(self, event: E) -> None:
        """同步发布事件,等待所有订阅者完成.

        Args:
            event: 待发布的事件.
        """
        subs = list(self._subs[type(event)])
        if not subs:
            return
        # 异常隔离: _safe 内部 try/except, 单个 subscriber 崩溃不影响其他订阅者
        async with asyncio.TaskGroup() as tg:
            for h in subs:
                tg.create_task(self._safe(h, event))

    def dispatch(self, event: E) -> None:
        """fire-and-forget. 派发到后台 task group, 不等待完成.

        使用前必须 ``await bus.start()``; 未 start 时抛 RuntimeError (fail-fast,
        避免静默丢事件). 想等待完成请用 ``publish``.

        Args:
            event: 待派发的事件.

        Raises:
            RuntimeError: bus 未 start.
        """
        tg = self._task_group
        if tg is None:
            msg = "EventBus 未 start, 无法 dispatch; 请先 await bus.start() 或改用 publish"
            raise RuntimeError(msg)
        tg.create_task(self.publish(event))

    @staticmethod
    async def _safe(h: Handler[Any], event: E) -> None:
        """安全调用 handler,捕获异常防止传染.

        Args:
            h: 处理函数.
            event: 事件.
        """
        try:
            await h(event)
        except BaseException as exc:
            if isinstance(exc, (SystemExit, KeyboardInterrupt, asyncio.CancelledError)):
                raise
            logger.warning(
                "subscriber raised | type=%s | handler=%s | %s: %s",
                type(event).__name__,
                getattr(h, "__qualname__", repr(h)),
                type(exc).__name__,
                exc,
            )


__all__ = ["EventBus", "Subscription"]
