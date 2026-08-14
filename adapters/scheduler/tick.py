# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TickSource - 本地定时触发,产 Envelope 走 Router.

每个 tick 触发一次,构造指定 type/text 的 Envelope(source.kind=TICK).

增强功能:
- 继承 SchedulerSource 基类,统一生命周期管理
- 支持 CalendarSpec 日历排除
- 支持触发钩子
- 支持每日触发次数限制
"""

from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, override

from adapters.scheduler.base import (
    CalendarSpec,
    DailyTriggerSpec,
    SchedulerSource,
)
from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class TickSpec(DailyTriggerSpec):
    """单个 tick 声明,兼容 DailyTriggerSpec.

    额外增强:
    - calendar: 日历排除规则
    - max_fire_per_day: 每天最大触发次数
    """

    calendar: CalendarSpec = field(default_factory=CalendarSpec)
    max_fire_per_day: int = 0  # 0 表示不限制


class TickSource(SchedulerSource):
    """按本地时间每日 HH:MM 触发一次.

    增强:
    - 继承 SchedulerSource,统一生命周期管理
    - 支持 CalendarSpec 日历排除
    - 支持触发前/后钩子
    - 支持每日触发次数限制
    """

    def __init__(
        self,
        *,
        name: str = "tick",
        ticks: list[TickSpec] | None = None,
    ) -> None:
        """Initialize TickSource.

        Args:
            name: Source name, defaults to "tick".
            ticks: Optional list of tick specs.
        """
        super().__init__(name=name)
        self._ticks: list[TickSpec] = list(ticks or [])
        self._fired_today: set[tuple[str, str]] = set()
        self._last_reset_date: str | None = None
        # 独立的暂停标记集合 (与 _fired_today 分离)
        self._paused_ticks: set[str] = set()
        # 未完成的 fire task, stop 时统一取消, 避免 asyncio.create_task 悬挂.
        self._fire_tasks: set[asyncio.Task[None]] = set()

    def add_tick(self, tick: TickSpec) -> None:
        """添加一个 tick."""
        self._ticks.append(tick)

    def remove_tick(self, tick_id: str) -> bool:
        """移除一个 tick.

        Args:
            tick_id: tick ID.

        Returns:
            bool: 是否成功移除.
        """
        for i, tick in enumerate(self._ticks):
            if tick.id == tick_id:
                self._ticks.pop(i)
                return True
        return False

    def pause_tick(self, tick_id: str) -> bool:
        """暂停指定 tick(不触发但保留配置).

        Args:
            tick_id: tick ID.

        Returns:
            bool: 是否成功暂停.
        """
        for tick in self._ticks:
            if tick.id == tick_id:
                self._paused_ticks.add(tick_id)
                logger.info("Tick 已暂停 | id=%s", tick_id)
                return True
        return False

    def resume_tick(self, tick_id: str) -> bool:
        """恢复指定 tick.

        Args:
            tick_id: tick ID.

        Returns:
            bool: 是否成功恢复.
        """
        if tick_id in self._paused_ticks:
            self._paused_ticks.remove(tick_id)
            logger.info("Tick 已恢复 | id=%s", tick_id)
            return True
        return False

    def list_ticks(self) -> list[str]:
        """列出所有 tick ID."""
        return [t.id for t in self._ticks]

    def get_tick_status(self, tick_id: str) -> dict[str, Any] | None:
        """获取 tick 状态.

        Args:
            tick_id: tick ID.

        Returns:
            状态字典,不存在返回 None.
        """
        for tick in self._ticks:
            if tick.id == tick_id:
                return {
                    "id": tick.id,
                    "at": tick.at,
                    "env_type": tick.env_type,
                    "is_paused": tick.id in self._paused_ticks,
                    "calendar": {
                        "exclude_weekdays": list(tick.calendar.exclude_weekdays),
                        "exclude_dates": list(tick.calendar.exclude_dates),
                    },
                }
        return None

    @override
    def _get_next_fire_seconds(self) -> float:
        """Calculate seconds until the next tick."""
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

    @override
    async def _fire_due_tasks(self) -> None:
        """检查并触发到期的 tick."""
        now = datetime.now(tz=UTC)
        today = now.strftime("%Y-%m-%d")

        # 每日重置
        if today != self._last_reset_date:
            self._fired_today.clear()
            self._last_reset_date = today

        cur = now.strftime("%H:%M")

        for tick in self._ticks:
            key = (today, tick.id)

            # 跳过已触发的
            if key in self._fired_today:
                continue

            # 跳过暂停的 tick
            if tick.id in self._paused_ticks:
                continue

            # 检查时间
            if tick.at != cur:
                continue

            # 检查日历排除
            if tick.calendar.is_excluded(now):
                logger.debug("Tick 因日历排除跳过 | id=%s | date=%s", tick.id, today)
                await self._notify_before_fire(tick.id)
                await self._notify_after_fire(tick.id, False)
                continue

            # 检查每日触发次数限制
            if tick.max_fire_per_day > 0:
                today_fired = sum(1 for k in self._fired_today if k[0] == today and k[1] == tick.id)
                if today_fired >= tick.max_fire_per_day:
                    continue

            # 触发
            self._fired_today.add(key)
            self._fire_tick(tick)

    def _fire_tick(self, tick: TickSpec) -> None:
        """触发单个 tick(异步执行).

        追踪 task 引用, stop 时统一 cancel 并 await, 避免 asyncio.create_task
        悬挂 (ruff asyncio-dangling-task). 完成时通过 done 回调从集合移除.
        """
        task = asyncio.create_task(self._fire_tick_async(tick))
        self._fire_tasks.add(task)
        task.add_done_callback(self._fire_tasks.discard)

    @override
    async def stop(self, timeout: float = 5.0) -> None:
        """停止调度源, 取消并等待所有未完成的 fire task.

        fire task 是被 create_task 派生的独立协程, 不随主循环 task 一起取消,
        必须显式回收, 否则跨事件循环生命周期泄漏.

        顺序 (勿反): 先 ``super().stop()`` 停主循环 (设 STOPPED + cancel 主
        loop task), 再回收 fire task. 若反序 (先回收 fire 再停主循环), 两者
        之间的 await 窗口内主循环仍可能触发新 fire, 新 task 逃过 ``pending``
        快照而被泄漏.
        """
        await super().stop(timeout=timeout)
        pending = list(self._fire_tasks)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._fire_tasks.clear()

    async def _fire_tick_async(self, tick: TickSpec) -> None:
        """异步触发 tick."""
        try:
            await self._notify_before_fire(tick.id)
            env = self._build_envelope(tick)
            if self._dispatch is not None:
                # inspect.isawaitable 是必要兼容 (勿删): fire_now 的测试/调用方
                # 可能传同步 dispatch 函数 (返回 None), 直接 await 会 TypeError.
                result = self._dispatch(env)
                if inspect.isawaitable(result):
                    await result
            await self._notify_after_fire(tick.id, True)
            logger.debug("TickSource 触发成功 | id=%s", tick.id)
        except Exception as exc:
            await self._notify_after_fire(tick.id, False)
            logger.warning(
                "tick dispatch 异常 | %s: %s",
                type(exc).__name__,
                exc,
            )

    @staticmethod
    def _build_envelope(tick: TickSpec) -> Envelope:
        """构建 Envelope."""
        return Envelope(
            id=new_envelope_id(),
            type=tick.env_type,
            source=SourceRef(kind=SourceKind.TICK, name=tick.id),
            msg_kind=MsgKind.TEXT,
            text=tick.text,
            content=dict(tick.content),
            trace_id=new_trace_id(),
            meta=SemanticMeta(topic=topic_from_type(tick.env_type)),
        )

    async def fire_now(self, tick: TickSpec | str) -> None:
        """立即触发一个 tick.

        注意:手动触发后会标记为已触发,避免同一分钟内重复触发。

        Args:
            tick: TickSpec 实例或 tick ID.
        """
        if self._dispatch is None:
            msg = "TickSource not started"
            raise RuntimeError(msg)

        # 支持按 ID 查找
        if isinstance(tick, str):
            for t in self._ticks:
                if t.id == tick:
                    tick = t
                    break
            else:
                msg = f"Tick not found: {tick}"
                raise ValueError(msg)

        # 标记为已触发,避免同一分钟内重复
        today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
        key = (today, tick.id)
        self._fired_today.add(key)

        await self._notify_before_fire(tick.id)
        env = self._build_envelope(tick)
        try:
            # inspect.isawaitable 是必要兼容 (勿删): 见 _fire_tick_async 注释.
            result = self._dispatch(env)
            if inspect.isawaitable(result):
                await result
            await self._notify_after_fire(tick.id, True)
        except Exception:
            await self._notify_after_fire(tick.id, False)
            raise

    @override
    def pause(self) -> None:
        """暂停调度."""
        self._state = self.State.PAUSED
        logger.info("TickSource 已暂停 | ticks=%d", len(self._ticks))

    @override
    def resume(self) -> None:
        """恢复调度."""
        self._state = self.State.RUNNING
        logger.info("TickSource 已恢复 | ticks=%d", len(self._ticks))


__all__ = ["TickSource", "TickSpec"]
