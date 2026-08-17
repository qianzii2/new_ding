# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Scheduler 抽象基类.

定义定时任务相关 Protocol 与基类:
- SchedulerSource: 调度源基类,统一生命周期管理
- TriggerSpec: 触发器规格
- CalendarSpec: 日历排除规则
"""

from __future__ import annotations

import asyncio
import inspect
from abc import abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum, auto
from typing import TYPE_CHECKING, Any, override

import anyio

from corepkg.runtime.logging import get_logger
from corepkg.runtime.source import DispatchFn, Source

if TYPE_CHECKING:
    from collections.abc import Callable

logger = get_logger(__name__)


# =============================================================================
# 触发模式枚举
# =============================================================================


class TriggerMode(Enum):
    """触发模式."""

    DAILY = auto()  # 每日 HH:MM
    INTERVAL = auto()  # 固定间隔
    CRON = auto()  # Cron 表达式 (预留)


# =============================================================================
# 日历排除规则
# =============================================================================


@dataclass(frozen=True)
class CalendarSpec:
    """日历排除规则,用于过滤特定日期不触发.

    与 features.schedule 的业务排班正交:这里只处理时间语义,
    不涉及业务值班/换班等概念.
    """

    exclude_dates: frozenset[str] = field(default_factory=frozenset)
    exclude_weekdays: frozenset[int] = field(default_factory=frozenset)
    exclude_holidays: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def weekends_only(cls) -> CalendarSpec:
        """排除工作日,只在周末触发.

        Python weekday(): 0=周一, 1=周二, ..., 5=周六, 6=周日
        周末 = 周六和周日 = {5, 6}
        """
        return cls(exclude_weekdays=frozenset({0, 1, 2, 3, 4}))

    @classmethod
    def weekdays_only(cls) -> CalendarSpec:
        """排除周末,只在工作日触发.

        Python weekday(): 0=周一, 1=周二, ..., 5=周六, 6=周日
        工作日 = 周一到周五 = {0, 1, 2, 3, 4}
        """
        return cls(exclude_weekdays=frozenset({5, 6}))

    @classmethod
    def empty(cls) -> CalendarSpec:
        """不做任何排除."""
        return cls()

    def is_excluded(self, dt: datetime | None = None) -> bool:
        """判断指定时间是否被排除.

        Args:
            dt: 要检查的时间,默认当前时间.

        Returns:
            bool: True 表示该日期被排除,不触发.
        """
        if dt is None:
            dt = datetime.now(tz=UTC)
        date_str = dt.strftime("%Y-%m-%d")

        if date_str in self.exclude_dates:
            return True
        if date_str in self.exclude_holidays:
            return True
        if dt.weekday() in self.exclude_weekdays:
            return True
        return False


# =============================================================================
# 触发器规格基类
# =============================================================================


@dataclass(frozen=True)
class TriggerSpec:
    """触发器规格基类."""

    id: str
    env_type: str = "tick.fire"
    text: str = ""
    content: dict[str, Any] = field(default_factory=dict)
    calendar: CalendarSpec = field(default_factory=CalendarSpec)
    max_fire_per_day: int = 0  # 0 表示不限制


@dataclass(frozen=True)
class DailyTriggerSpec(TriggerSpec):
    """每日 HH:MM 触发规格."""

    at: str = "00:00"  # "HH:MM"


@dataclass(frozen=True)
class IntervalTriggerSpec(TriggerSpec):
    """固定间隔触发规格."""

    interval_seconds: float = 60.0
    # 注意:jitter_seconds 字段保留但当前实现已禁用,仅作 API 兼容
    jitter_seconds: float = 0.0
    # 连续失败后的退避倍数(默认 2x,最大退避 30 分钟)
    backoff_multiplier: float = 2.0
    max_backoff_seconds: float = 1800.0


# =============================================================================
# 调度源基类
# =============================================================================


class SchedulerSource(Source):
    """调度源基类,统一生命周期管理.

    所有调度器(TickSource/IntervalSource)都应继承此类.
    提供:
    - 统一的启动/停止/暂停/恢复接口
    - 任务状态追踪
    - 指标收集点
    """

    class State(Enum):
        """调度源状态."""

        STOPPED = auto()
        RUNNING = auto()
        PAUSED = auto()

    def __init__(self, *, name: str = "scheduler") -> None:
        """Initialize SchedulerSource.

        Args:
            name: Source name.
        """
        self.name = name
        self._state = self.State.STOPPED
        # 注意: _task 类型当前绑定 asyncio.Task (非 anyio 抽象).
        # 原因: anyio 不提供裸后台任务 spawn API, SchedulerSource 需要在
        # start() 中用 asyncio.create_task 派生后台循环. 若未来切换到 trio
        # 后端, 需将 _loop 改为 trio 原生方式.
        self._task: asyncio.Task[None] | None = None
        self._dispatch: DispatchFn | None = None

        # 调度钩子 (子类可覆盖)
        self._on_before_fire: list[Callable[[str], None]] = []
        self._on_after_fire: list[Callable[[str, bool], None]] = []

    @property
    def state(self) -> State:
        """当前状态."""
        return self._state

    def is_running(self) -> bool:
        """是否正在运行."""
        return self._state == self.State.RUNNING

    def is_paused(self) -> bool:
        """是否暂停."""
        return self._state == self.State.PAUSED

    def is_healthy(self) -> bool:
        """健康检查.

        子类可覆盖以提供更具体的健康判断。
        默认返回 True(仅检查状态).
        """
        return self._state != self.State.STOPPED

    def add_before_fire_hook(self, hook: Callable[..., Any]) -> None:
        """注册触发前钩子.

        支持同步和异步钩子:
        - 同步: def hook(task_id: str) -> None
        - 异步: async def hook(task_id: str) -> None

        Args:
            hook: 回调函数.
        """
        self._on_before_fire.append(hook)

    def add_after_fire_hook(self, hook: Callable[..., Any]) -> None:
        """注册触发后钩子.

        支持同步和异步钩子:
        - 同步: def hook(task_id: str, success: bool) -> None
        - 异步: async def hook(task_id: str, success: bool) -> None

        Args:
            hook: 回调函数.
        """
        self._on_after_fire.append(hook)

    async def _notify_before_fire(self, task_id: str) -> None:
        """通知触发前钩子(支持 sync/async)."""
        for hook in self._on_before_fire:
            try:
                if inspect.iscoroutinefunction(hook):
                    await hook(task_id)
                else:
                    hook(task_id)
            except Exception:
                logger.debug("before_fire hook 异常 | task_id=%s", task_id)

    async def _notify_after_fire(self, task_id: str, success: bool) -> None:
        """通知触发后钩子(支持 sync/async)."""
        for hook in self._on_after_fire:
            try:
                if inspect.iscoroutinefunction(hook):
                    await hook(task_id, success)
                else:
                    hook(task_id, success)
            except Exception:
                logger.debug("after_fire hook 异常 | task_id=%s", task_id)

    @abstractmethod
    def _get_next_fire_seconds(self) -> float:
        """计算距离下次触发的秒数.

        子类必须实现.
        """
        ...

    @abstractmethod
    async def _fire_due_tasks(self) -> None:
        """执行所有到期的任务.

        子类必须实现.
        """
        ...

    @abstractmethod
    def pause(self) -> None:
        """暂停调度."""
        ...

    @abstractmethod
    def resume(self) -> None:
        """恢复调度."""
        ...

    @override
    async def start(self, dispatch: DispatchFn) -> None:
        """启动调度源.

        若已有运行中的 task (重复 start), 先 cancel 旧 task 避免 leak.
        历史包袱: 早期实现直接 ``asyncio.create_task`` 创建新 task, 旧 task
        永远在后台跑 -- 现在先 cancel.
        """
        if self._task is not None and not self._task.done():
            # 取消旧 task; 不要 await (避免 stop() 调用时阻塞 start()).
            # 注意: 旧 task 的 cancel() 触发 _loop() 内的 ``except CancelledError: break``,
            # 自然退出. 这里不等它完成, 让新 start 立即生效.
            self._task.cancel()

        self._dispatch = dispatch
        self._state = self.State.RUNNING
        self._task = asyncio.create_task(self._loop())

    @override
    async def stop(self, timeout: float = 5.0) -> None:
        """停止调度源.

        Args:
            timeout: 等待任务完成的最大秒数,默认 5 秒。
        """
        self._state = self.State.STOPPED
        if self._task is not None:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=timeout)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            self._task = None
        self._dispatch = None

    async def _loop(self) -> None:
        """主循环.

        注意:睡眠采用分片策略(max_slice=1s),确保 pause/resume 最多延迟 1 秒生效,
        避免长时间 sleep 阻塞导致状态变更响应延迟.
        """
        max_slice = 1.0  # 最大分片时长(秒)

        while self._state != self.State.STOPPED:
            try:
                if self._state == self.State.RUNNING:
                    await self._fire_due_tasks()
                    remaining = self._get_next_fire_seconds()

                    # 分片睡眠:避免长时间阻塞导致 pause/resume 延迟
                    while remaining > 0 and self._state == self.State.RUNNING:
                        slice_dur = min(remaining, max_slice)
                        await anyio.sleep(slice_dur)
                        remaining -= slice_dur
                else:
                    # PAUSED 状态,降低 CPU 占用
                    await anyio.sleep(1.0)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(
                    "SchedulerSource 循环异常 | %s: %s",
                    type(exc).__name__,
                    exc,
                )
                await anyio.sleep(1.0)


__all__ = [
    "CalendarSpec",
    "DailyTriggerSpec",
    "IntervalTriggerSpec",
    "SchedulerSource",
    "TriggerMode",
    "TriggerSpec",
]
