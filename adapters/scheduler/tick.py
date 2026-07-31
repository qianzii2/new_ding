# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TickSource - 本地定时触发,产 Envelope 走 Router..

每个 tick 触发一次,构造指定 type/text 的 Envelope(source.kind=TICK).
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, override

import anyio

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

logger = get_logger(__name__)


@dataclass(frozen=True)
class TickSpec:
    """单个 tick 声明.."""

    id: str
    at: str  # "HH:MM"
    env_type: str = "tick.fire"
    text: str = ""
    content: dict[str, Any] = field(default_factory=dict)


class TickSource(Source):
    """按本地时间每日 HH:MM 触发一次..

    - ``use_anyio=True`` 时,sleep 用 anyio.sleep(可在 taskgroup 内被取消),
      同时精确"睡到下个 HH:MM"取代 20s 轮询.
    - ``use_anyio=False``(默认)保持原 20s 轮询,行为不变.
    """

    _DEFAULT_POLL_INTERVAL: float = 20.0

    def __init__(
        self,
        *,
        name: str = "tick",
        ticks: list[TickSpec] | None = None,
        use_anyio: bool = False,
    ) -> None:
        """Initialize TickSource.

        Args:
            name: Source name, defaults to "tick".
            ticks: Optional list of tick specs.
            use_anyio: Whether to use anyio for sleep (allows cancellation).
        """
        self.name = name
        self._ticks: list[TickSpec] = list(ticks or [])
        self._use_anyio = use_anyio
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._dispatch: DispatchFn | None = None
        self._fired_today: set[tuple[str, str]] = set()
        self._last_reset_date: str | None = None

    def add_tick(self, tick: TickSpec) -> None:
        """添加一个 tick.."""
        self._ticks.append(tick)

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        self._dispatch = dispatch
        self._running = True
        self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        """主循环.."""
        while self._running:
            try:
                await self._tick_once()
            except Exception as exc:
                logger.warning(
                    "TickSource tick 异常 | %s: %s",
                    type(exc).__name__,
                    exc,
                )
            if self._use_anyio:
                sleep_for = self._seconds_until_next_tick()
                if sleep_for > 0:
                    await anyio.sleep(sleep_for)
            else:
                await asyncio.sleep(self._DEFAULT_POLL_INTERVAL)

    def _seconds_until_next_tick(self) -> float:
        """Calculate seconds until the next tick.

        Returns:
            float: Seconds until next tick, max 60.0 if no ticks.
        """
        if not self._ticks:
            return 60.0
        now = datetime.now(tz=UTC)
        earliest: float | None = None
        for tick in self._ticks:
            try:
                hh, mm = (int(x) for x in tick.at.split(":"))
            except (ValueError, AttributeError):
                continue
            target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            diff = (target - now).total_seconds()
            if earliest is None or diff < earliest:
                earliest = diff
        return earliest if earliest is not None else 60.0

    async def _tick_once(self) -> None:
        now = datetime.now(tz=UTC)
        today = now.strftime("%Y-%m-%d")
        if today != self._last_reset_date:
            self._fired_today.clear()
            self._last_reset_date = today
        cur = now.strftime("%H:%M")
        for tick in self._ticks:
            key = (today, tick.id)
            if key in self._fired_today:
                continue
            if tick.at != cur:
                continue
            self._fired_today.add(key)
            env = self._build_envelope(tick)
            if self._dispatch is not None:
                try:
                    await self._dispatch(env)
                except Exception as exc:
                    logger.warning(
                        "tick dispatch 异常 | %s: %s",
                        type(exc).__name__,
                        exc,
                    )

    @staticmethod
    def _build_envelope(tick: TickSpec) -> Envelope:
        return Envelope(
            id=new_envelope_id(),
            type=tick.env_type,
            source=SourceRef(kind=SourceKind.TICK, name=tick.id),
            msg_kind=MsgKind.TEXT,
            text=tick.text,
            content=dict(tick.content),
            trace_id=new_trace_id(),
            topic=topic_from_type(tick.env_type),
        )

    async def fire_now(self, tick: TickSpec) -> None:
        """Immediately fire a tick (for testing).

        Raises:
            RuntimeError: If the source has not been started.
        """
        if self._dispatch is None:
            msg = "TickSource not started"
            raise RuntimeError(msg)
        result = self._dispatch(self._build_envelope(tick))
        if inspect.isawaitable(result):
            await result

    @override
    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None
        self._dispatch = None


__all__ = ["TickSource", "TickSpec"]
