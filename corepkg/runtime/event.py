"""EventBus - 进程内事件总线(D1)。

- subscribe(event_type, handler) 注册订阅。
- publish(event) 同步等待所有订阅者完成。
- dispatch(event) fire-and-forget,给生产侧用。
- 失败隔离:每个订阅者独立 try/except,不会传染。

注意:事件类型(如 HandlerFailed,IntentRaised)定义在同目录的 events.py 中。
两个文件职责分明:event.py 是总线,events.py 是事件类型定义。
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, Callable, Coroutine, TypeVar

from .logging import get_logger

E = TypeVar("E")
Handler = Callable[[E], Coroutine[Any, Any, None]]

logger = get_logger(__name__)


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[type, list[Handler]] = defaultdict(list)

    def subscribe(self, event_type: type[E], handler: Handler[E]) -> None:
        self._subs[event_type].append(handler)  # type: ignore[arg-type]

    def subscribe_many(self, mapping: dict[type, list[Handler]]) -> None:
        for t, hs in mapping.items():
            for h in hs:
                self.subscribe(t, h)

    def subscriber_count(self, event_type: type) -> int:
        return len(self._subs[event_type])

    async def publish(self, event: E) -> None:
        subs = list(self._subs[type(event)])
        if not subs:
            return
        # 异常隔离:return_exceptions=True 防止单个 subscriber 崩溃导致其他订阅者收不到通知
        await asyncio.gather(*(self._safe(h, event) for h in subs), return_exceptions=True)

    def dispatch(self, event: E) -> asyncio.Task[None]:
        """fire-and-forget。返回 Task 方便测试时 await。"""
        return asyncio.create_task(self.publish(event))

    @staticmethod
    async def _safe(h: Handler, event: E) -> None:
        try:
            await h(event)
        except Exception as exc:  # noqa: BLE001 - 隔离用
            logger.warning(
                "subscriber raised | type=%s | handler=%s | %s: %s",
                type(event).__name__,
                getattr(h, "__qualname__", repr(h)),
                type(exc).__name__,
                exc,
            )


__all__ = ["EventBus"]
