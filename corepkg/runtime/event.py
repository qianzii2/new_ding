# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""EventBus - 进程内事件总线.

- subscribe(event_type, handler) 注册订阅.
- publish(event) 同步等待所有订阅者完成.
- dispatch(event) fire-and-forget,给生产侧用.
- 失败隔离:每个订阅者独立 try/except,不会传染.
- Subscription 返回值可调用 unsubscribe() 取消订阅.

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


class _EventBus:
    """进程内事件总线."""

    def __init__(self) -> None:
        self._subs: dict[type, list[Handler[Any]]] = defaultdict(list)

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
        # 去重: 如果 handler 已存在，返回现有 Subscription（而非追加）
        handlers = self._subs[event_type]
        if handler in handlers:
            # 返回一个哑 Subscription（unsubscribe 时实际不影响已存在的订阅）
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
        # 异常隔离:return_exceptions=True 防止单个 subscriber 崩溃导致其他订阅者收不到通知
        await asyncio.gather(*(self._safe(h, event) for h in subs), return_exceptions=True)

    def dispatch(self, event: E) -> asyncio.Task[None]:
        """fire-and-forget.返回 Task 方便测试时 await.

        Args:
            event: 待派发的事件.

        Returns:
            asyncio.Task[None]: 异步任务.
        """
        return asyncio.create_task(self.publish(event))

    @staticmethod
    async def _safe(h: Handler[Any], event: E) -> None:
        """安全调用 handler,捕获异常防止传染.

        Args:
            h: 处理函数.
            event: 事件.
        """
        try:
            await h(event)
        except Exception as exc:
            logger.warning(
                "subscriber raised | type=%s | handler=%s | %s: %s",
                type(event).__name__,
                getattr(h, "__qualname__", repr(h)),
                type(exc).__name__,
                exc,
            )


EventBus = _EventBus


__all__ = ["EventBus", "Subscription"]
