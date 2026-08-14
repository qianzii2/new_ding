# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""调度状态持久化.

将调度器的触发状态持久化到 Storage,支持:
- 重启后恢复触发计数
- 防止重复触发
- 触发历史追踪

依赖 Storage Protocol (corepkg.runtime.ports.Storage).
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.runtime.ports import Storage

logger = get_logger(__name__)

# 存储键名前缀
_KEY_PREFIX = "scheduler:state:"


@dataclass(frozen=True)
class TriggerRecord:
    """单次触发记录."""

    task_id: str
    fired_at: datetime
    fired_count: int
    success: bool
    error: str | None = None


@dataclass
class SchedulerState:
    """调度器状态快照.

    注意:此类无 frozen=True,支持直接赋值字段(如 _deserialize_state 中的用法)。
    这是设计选择,非遗漏——持久化场景需要直接修改字段值。
    """

    task_id: str
    last_fired_at: datetime | None = None
    fire_count_today: int = 0
    last_reset_date: str | None = None
    total_fire_count: int = 0
    consecutive_failures: int = 0
    last_success: datetime | None = None
    records: list[TriggerRecord] = field(default_factory=list)


class SchedulerPersistence:
    """调度状态持久化.

    将调度器状态保存到 Storage,支持重启恢复.

    示例::

        # 创建持久化器
        persist = SchedulerPersistence(storage=my_storage)

        # 记录触发
        await persist.record_fire("heartbeat", success=True)

        # 检查是否应该触发 (防重复)
        should_fire = await persist.should_fire("daily_report")

        # 恢复状态
        state = await persist.restore("heartbeat")
    """

    def __init__(
        self,
        storage: Storage,
        *,
        max_records: int = 100,
        persist_interval: float = 30.0,
    ) -> None:
        """Initialize SchedulerPersistence.

        Args:
            storage: Storage 实例.
            max_records: 每个任务保留的最大历史记录数.
            persist_interval: 自动持久化间隔(秒).
        """
        self._storage = storage
        self._max_records = max_records
        self._persist_interval = persist_interval
        self._cache: dict[str, SchedulerState] = {}
        self._lock = asyncio.Lock()
        self._persist_task: asyncio.Task[None] | None = None
        self._dirty_keys: set[str] = set()

    def _state_key(self, task_id: str) -> str:
        """生成存储键名."""
        return f"{_KEY_PREFIX}{task_id}"

    async def record_fire(
        self,
        task_id: str,
        success: bool,
        error: str | None = None,
    ) -> None:
        """记录一次触发.

        Args:
            task_id: 任务 ID.
            success: 是否成功.
            error: 错误信息(可选).
        """
        async with self._lock:
            now = datetime.now(tz=UTC)
            today = now.strftime("%Y-%m-%d")

            state = await self._get_state(task_id)

            # 检查是否需要重置每日计数
            if state.last_reset_date != today:
                state.fire_count_today = 0
                state.last_reset_date = today

            # 记录触发
            state.last_fired_at = now
            state.fire_count_today += 1
            state.total_fire_count += 1

            if success:
                state.consecutive_failures = 0
                state.last_success = now
            else:
                state.consecutive_failures += 1

            # 添加历史记录
            record = TriggerRecord(
                task_id=task_id,
                fired_at=now,
                fired_count=state.fire_count_today,
                success=success,
                error=error,
            )
            state.records.append(record)

            # 限制记录数量
            if len(state.records) > self._max_records:
                state.records = state.records[-self._max_records:]

            self._dirty_keys.add(task_id)

    async def should_fire(
        self,
        task_id: str,
        max_per_day: int = 0,
    ) -> bool:
        """检查任务今天是否应该触发.

        Args:
            task_id: 任务 ID.
            max_per_day: 每天最大触发次数,0 表示不限制.

        Returns:
            bool: 是否应该触发.
        """
        async with self._lock:
            state = await self._get_state(task_id)
            now = datetime.now(tz=UTC)
            today = now.strftime("%Y-%m-%d")

            # 检查是否需要重置
            if state.last_reset_date != today:
                state.fire_count_today = 0
                state.last_reset_date = today
                self._dirty_keys.add(task_id)

            if max_per_day > 0 and state.fire_count_today >= max_per_day:
                return False

            return True

    async def get_state(self, task_id: str) -> SchedulerState | None:
        """获取任务状态.

        Args:
            task_id: 任务 ID.

        Returns:
            SchedulerState | None: 状态快照,不存在返回 None.
        """
        async with self._lock:
            return await self._get_state(task_id)

    async def get_all_states(self) -> dict[str, SchedulerState]:
        """获取所有任务状态.

        Returns:
            dict[str, SchedulerState]: task_id -> 状态.
        """
        async with self._lock:
            return dict(self._cache)

    async def reset_daily(self, task_id: str) -> None:
        """重置每日计数.

        Args:
            task_id: 任务 ID.
        """
        async with self._lock:
            if task_id in self._cache:
                state = self._cache[task_id]
                state.fire_count_today = 0
                state.last_reset_date = datetime.now(tz=UTC).strftime("%Y-%m-%d")
                self._dirty_keys.add(task_id)

    async def reset_all_daily(self) -> None:
        """重置所有每日计数."""
        async with self._lock:
            today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
            for task_id in self._cache:
                state = self._cache[task_id]
                state.fire_count_today = 0
                state.last_reset_date = today
            self._dirty_keys.update(self._cache.keys())

    async def clear(self, task_id: str) -> None:
        """清除任务状态.

        Args:
            task_id: 任务 ID.
        """
        async with self._lock:
            if task_id in self._cache:
                del self._cache[task_id]
            key = self._state_key(task_id)
            await self._storage.delete(key)

    async def persist(self, task_id: str) -> None:
        """手动持久化指定任务状态.

        Args:
            task_id: 任务 ID.
        """
        async with self._lock:
            await self._persist_state(task_id)

    async def persist_all(self) -> None:
        """持久化所有脏状态."""
        async with self._lock:
            for task_id in self._dirty_keys:
                await self._persist_state(task_id)
            self._dirty_keys.clear()

    async def start_auto_persist(self) -> None:
        """启动自动持久化任务."""
        if self._persist_task is not None:
            return
        self._persist_task = asyncio.create_task(self._auto_persist_loop())

    async def stop_auto_persist(self) -> None:
        """停止自动持久化任务."""
        if self._persist_task is not None:
            self._persist_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._persist_task
            self._persist_task = None

    async def _get_state(self, task_id: str) -> SchedulerState:
        """获取或创建任务状态(内部方法,需持有锁)."""
        if task_id in self._cache:
            return self._cache[task_id]

        # 尝试从存储加载
        key = self._state_key(task_id)
        # Storage 协议只有 save/load/delete (get/set 别名已删除), 必须用 load
        # (曾误用 get 导致 AttributeError 被下方 except 吞掉, 状态永远无法恢复).
        data = await self._storage.load(key)
        if data is not None:
            try:
                state = self._deserialize_state(task_id, data)
                self._cache[task_id] = state
                return state
            except Exception:
                logger.debug("加载调度状态失败 | task_id=%s", task_id)

        # 创建新状态
        state = SchedulerState(task_id=task_id)
        self._cache[task_id] = state
        return state

    async def _persist_state(self, task_id: str) -> None:
        """持久化单个任务状态(内部方法,需持有锁)."""
        if task_id not in self._cache:
            return

        state = self._cache[task_id]
        data = self._serialize_state(state)
        key = self._state_key(task_id)
        await self._storage.save(key, data)

    async def _auto_persist_loop(self) -> None:
        """自动持久化循环."""
        while True:
            try:
                await asyncio.sleep(self._persist_interval)
                await self.persist_all()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.debug("自动持久化异常: %s", exc_info=True)

    def _serialize_state(self, state: SchedulerState) -> dict[str, Any]:
        """序列化状态为字典."""
        return {
            "task_id": state.task_id,
            "last_fired_at": state.last_fired_at.isoformat() if state.last_fired_at else None,
            "fire_count_today": state.fire_count_today,
            "last_reset_date": state.last_reset_date,
            "total_fire_count": state.total_fire_count,
            "consecutive_failures": state.consecutive_failures,
            "last_success": state.last_success.isoformat() if state.last_success else None,
            "records": [
                {
                    "task_id": r.task_id,
                    "fired_at": r.fired_at.isoformat(),
                    "fired_count": r.fired_count,
                    "success": r.success,
                    "error": r.error,
                }
                for r in state.records
            ],
        }

    def _deserialize_state(self, task_id: str, data: dict[str, Any]) -> SchedulerState:
        """从字典反序列化状态."""
        state = SchedulerState(task_id=task_id)
        state.last_fired_at = (
            datetime.fromisoformat(data["last_fired_at"])
            if data.get("last_fired_at")
            else None
        )
        state.fire_count_today = data.get("fire_count_today", 0)
        state.last_reset_date = data.get("last_reset_date")
        state.total_fire_count = data.get("total_fire_count", 0)
        state.consecutive_failures = data.get("consecutive_failures", 0)
        state.last_success = (
            datetime.fromisoformat(data["last_success"])
            if data.get("last_success")
            else None
        )
        state.records = [
            TriggerRecord(
                task_id=r["task_id"],
                fired_at=datetime.fromisoformat(r["fired_at"]),
                fired_count=r["fired_count"],
                success=r["success"],
                error=r.get("error"),
            )
            for r in data.get("records", [])
        ]
        return state


__all__ = ["SchedulerPersistence", "SchedulerState", "TriggerRecord"]
