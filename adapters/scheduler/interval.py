# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""IntervalSource - 固定间隔触发器.

每隔指定秒数触发一次,支持:
- 固定间隔 (如每 5 分钟)
- 触发次数限制
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, override

from adapters.scheduler.base import (
    IntervalTriggerSpec,
    SchedulerSource,
)
from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef
from corepkg.contracts.semantic import topic_from_type
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class IntervalTask:
    """间隔任务声明."""

    spec: IntervalTriggerSpec
    last_fired: datetime | None = None
    fire_count: int = 0
    # 每日触发计数 (用于 max_fire_per_day)
    _fire_count_today: int = 0
    _last_reset_date: str | None = None
    # 失败退避状态
    _consecutive_failures: int = 0
    _current_backoff_until: datetime | None = None

    def reset_daily(self, today: str) -> IntervalTask:
        """如果日期变了,重置每日计数,返回新实例."""
        if self._last_reset_date != today:
            return IntervalTask(
                spec=self.spec,
                last_fired=self.last_fired,
                fire_count=self.fire_count,
                _fire_count_today=0,
                _last_reset_date=today,
                _consecutive_failures=self._consecutive_failures,
                _current_backoff_until=self._current_backoff_until,
            )
        return self

    @property
    def fire_count_today(self) -> int:
        """今日触发次数."""
        return self._fire_count_today

    def is_in_backoff(self, now: datetime) -> bool:
        """是否在退避期内."""
        if self._current_backoff_until is None:
            return False
        return now < self._current_backoff_until


class IntervalSource(SchedulerSource):
    """固定间隔触发器.

    支持:
    - 多个间隔任务并行
    - 每日触发次数限制
    - 日历排除

    示例::

        source = IntervalSource(name="interval")
        source.add_task(
            IntervalTriggerSpec(
                id="heartbeat",
                interval_seconds=300,  # 5 分钟
                env_type="system.heartbeat",
            )
        )
    """

    def __init__(
        self,
        *,
        name: str = "interval",
        tasks: list[IntervalTriggerSpec] | None = None,
    ) -> None:
        """Initialize IntervalSource.

        Args:
            name: Source name.
            tasks: 初始任务列表.
        """
        super().__init__(name=name)
        self._tasks: list[IntervalTask] = [IntervalTask(spec=spec) for spec in (tasks or [])]
        self._running_tasks: dict[str, asyncio.Task[None]] = {}

    def add_task(self, spec: IntervalTriggerSpec) -> None:
        """添加一个间隔任务.

        Args:
            spec: 任务规格.
        """
        self._tasks.append(IntervalTask(spec=spec))

    def remove_task(self, task_id: str) -> bool:
        """移除一个间隔任务.

        Args:
            task_id: 任务 ID.

        Returns:
            bool: 是否成功移除.
        """
        for i, task in enumerate(self._tasks):
            if task.spec.id == task_id:
                # 如果任务正在运行,取消它
                if task_id in self._running_tasks:
                    running = self._running_tasks.pop(task_id)
                    running.cancel()
                self._tasks.pop(i)
                return True
        return False

    def pause_task(self, task_id: str) -> bool:
        """暂停指定任务.

        Args:
            task_id: 任务 ID.

        Returns:
            bool: 是否成功暂停.
        """
        if task_id in self._running_tasks:
            self._running_tasks[task_id].cancel()
            self._running_tasks.pop(task_id, None)
            logger.info("任务已暂停 | task_id=%s", task_id)
            return True
        return False

    def resume_task(self, task_id: str) -> None:
        """恢复指定任务.

        Args:
            task_id: 任务 ID.
        """
        for i, task in enumerate(self._tasks):
            if task.spec.id == task_id:
                self._running_tasks[task_id] = asyncio.create_task(self._run_interval_task(task, i))
                logger.info("任务已恢复 | task_id=%s", task_id)
                return

    def get_task_status(self, task_id: str) -> dict[str, Any] | None:
        """获取任务状态.

        Args:
            task_id: 任务 ID.

        Returns:
            任务状态字典,不存在返回 None.
        """
        for task in self._tasks:
            if task.spec.id == task_id:
                return {
                    "id": task.spec.id,
                    "interval_seconds": task.spec.interval_seconds,
                    "fire_count": task.fire_count,
                    "fire_count_today": task.fire_count_today,
                    "last_fired": task.last_fired.isoformat() if task.last_fired else None,
                    "is_running": task_id in self._running_tasks,
                    "env_type": task.spec.env_type,
                }
        return None

    def list_tasks(self) -> list[str]:
        """列出所有任务 ID."""
        return [t.spec.id for t in self._tasks]

    @override
    def _get_next_fire_seconds(self) -> float:
        """返回所有任务中最近的下次触发时间.

        优先级:
        1. 已到期的任务(不在退避期) → 立即触发(0.1s)
        2. 在退避期内的任务 → 返回退避剩余时间
        3. 其他任务 → 返回间隔剩余时间
        """
        now = datetime.now(tz=UTC)
        min_seconds: float | None = None

        for task in self._tasks:
            if task.spec.id in self._running_tasks:
                continue

            # 注: 此处只读快照, 不调 ``task.reset_daily(today)`` 写回列表 --
            # 旧实现每次循环都构造一个临时 IntervalTask 实例然后丢弃, 性能浪费
            # 且没有语义收益 (真正的重置由 ``_fire_due_tasks`` 完成后写回 ``self._tasks[i]``).
            # 这里直接读 ``_last_reset_date`` 即可判断 "是否处于退避期".
            if task.is_in_backoff(now):
                continue

            if task.last_fired is None:
                return 0.1  # 首次立即触发

            elapsed = (now - task.last_fired).total_seconds()
            remaining = task.spec.interval_seconds - elapsed

            if remaining <= 0:
                return 0.1  # 已到期,立即触发
            if min_seconds is None or remaining < min_seconds:
                min_seconds = remaining

        return min_seconds if min_seconds is not None else 1.0

    @override
    async def _fire_due_tasks(self) -> None:
        """检查并触发到期任务."""
        now = datetime.now(tz=UTC)
        today = now.strftime("%Y-%m-%d")

        for i, task in enumerate(self._tasks):
            # 跳过正在运行的任务
            if task.spec.id in self._running_tasks:
                continue

            # 检查并重置每日计数
            task = task.reset_daily(today)
            self._tasks[i] = task  # 更新列表中的引用

            # 检查退避期
            if task.is_in_backoff(now):
                logger.debug(
                    "任务在退避期内 | task_id=%s | until=%s",
                    task.spec.id,
                    task._current_backoff_until,
                )
                continue

            # 检查日历排除
            if task.spec.calendar.is_excluded(now):
                continue

            # 检查触发次数限制 (使用每日计数)
            if task.spec.max_fire_per_day > 0:
                if task._fire_count_today >= task.spec.max_fire_per_day:
                    continue

            # 检查是否到期
            if task.last_fired is None:
                should_fire = True
            else:
                elapsed = (now - task.last_fired).total_seconds()
                should_fire = elapsed >= task.spec.interval_seconds

            if should_fire:
                self._running_tasks[task.spec.id] = asyncio.create_task(
                    self._run_interval_task(task, i)
                )

    async def _run_interval_task(self, task: IntervalTask, task_index: int) -> None:
        """运行单个间隔任务."""
        task_id = task.spec.id

        try:
            await self._notify_before_fire(task_id)

            env = self._build_envelope(task.spec)
            if self._dispatch is not None:
                await self._dispatch(env)

            # 更新状态 (生成新实例),成功时重置失败计数
            now = datetime.now(tz=UTC)
            today = now.strftime("%Y-%m-%d")
            updated_task = IntervalTask(
                spec=task.spec,
                last_fired=now,
                fire_count=task.fire_count + 1,
                _fire_count_today=task._fire_count_today + 1,
                _last_reset_date=today,
                _consecutive_failures=0,  # 成功后重置
                _current_backoff_until=None,
            )
            self._tasks[task_index] = updated_task

            await self._notify_after_fire(task_id, True)
            logger.debug(
                "IntervalSource 触发成功 | task_id=%s | count=%d | today=%d",
                task_id,
                updated_task.fire_count,
                updated_task.fire_count_today,
            )
        except Exception as exc:
            await self._notify_after_fire(task_id, False)
            logger.warning(
                "IntervalSource 触发异常 | task_id=%s | %s: %s",
                task_id,
                type(exc).__name__,
                exc,
            )

            # 计算退避时间
            now = datetime.now(tz=UTC)
            failures = task._consecutive_failures + 1
            backoff_seconds = min(
                task.spec.interval_seconds * (task.spec.backoff_multiplier**failures),
                task.spec.max_backoff_seconds,
            )
            backoff_until = datetime.fromtimestamp(now.timestamp() + backoff_seconds, tz=UTC)

            # 更新退避状态
            updated_task = IntervalTask(
                spec=task.spec,
                last_fired=task.last_fired,
                fire_count=task.fire_count,
                _fire_count_today=task._fire_count_today,
                _last_reset_date=task._last_reset_date,
                _consecutive_failures=failures,
                _current_backoff_until=backoff_until,
            )
            self._tasks[task_index] = updated_task
            logger.info(
                "任务退避 | task_id=%s | failures=%d | backoff=%.1fs",
                task_id,
                failures,
                backoff_seconds,
            )
        finally:
            # safe remove: 任务可能被多次取消或在 stop 中已清理
            self._running_tasks.pop(task_id, None)

    def _build_envelope(self, spec: IntervalTriggerSpec) -> Envelope:
        """构建 Envelope."""
        return Envelope(
            id=new_envelope_id(),
            type=spec.env_type,
            source=SourceRef(kind=SourceKind.INTERVAL, name=spec.id),
            msg_kind=MsgKind.TEXT,
            text=spec.text,
            content=dict(spec.content),
            trace_id=new_trace_id(),
            meta=SemanticMeta(topic=topic_from_type(spec.env_type)),
        )

    @override
    def pause(self) -> None:
        """暂停所有任务."""
        self._state = self.State.PAUSED
        for task_id in list(self._running_tasks.keys()):
            self._running_tasks[task_id].cancel()
            self._running_tasks.pop(task_id, None)
        logger.info("IntervalSource 已暂停 | tasks=%d", len(self._tasks))

    @override
    def resume(self) -> None:
        """恢复所有任务."""
        self._state = self.State.RUNNING
        for i, task in enumerate(self._tasks):
            if task.spec.id not in self._running_tasks:
                self._running_tasks[task.spec.id] = asyncio.create_task(
                    self._run_interval_task(task, i)
                )
        logger.info("IntervalSource 已恢复 | tasks=%d", len(self._tasks))

    @override
    async def stop(self, timeout: float = 5.0) -> None:
        """停止调度源, 取消并等待所有运行中的 fire task.

        fire task 是被 create_task 派生的独立协程, 必须显式回收, 否则跨事件
        循环生命周期泄漏.

        顺序 (勿反): 先 ``super().stop()`` 停主循环, 再回收 fire task; 反序会
        在 await 窗口内让主循环再触发新 fire, 新 task 逃过快照被泄漏.
        """
        await super().stop(timeout=timeout)
        pending = list(self._running_tasks.values())
        for task_handle in pending:
            task_handle.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._running_tasks.clear()


__all__ = ["IntervalSource", "IntervalTask", "IntervalTriggerSpec"]
