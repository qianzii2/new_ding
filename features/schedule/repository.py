# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""InMemoryScheduleRepository - 进程内实现."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import override

from features.schedule.model import Schedule, ScheduleRepository, ScheduleType

# 周末判断阈值 (weekday() 返回 0-6, 5=周六, 6=周日)
_WEEKEND_THRESHOLD = 5


class _InMemoryScheduleRepository(ScheduleRepository):
    """内存实现排班仓储."""

    def __init__(self) -> None:
        self._table: dict[ScheduleType, list[str]] = {
            ScheduleType.WEEKDAY: ["张三", "李四"],
            ScheduleType.WEEKEND: ["王五"],
        }

    @override
    async def get_today(self) -> Schedule:
        """获取今日排班.

        Returns:
            Schedule: 今日排班.
        """
        dt = datetime.now(tz=UTC).astimezone()
        stype = ScheduleType.WEEKEND if dt.weekday() >= _WEEKEND_THRESHOLD else ScheduleType.WEEKDAY
        return Schedule(schedule_type=stype, oncall_staff=list(self._table[stype]))

    @override
    async def swap(self, old_staff: str, new_staff: str) -> bool:
        """换班.

        Args:
            old_staff: 原值班人.
            new_staff: 新值班人.

        Returns:
            bool: 是否成功.
        """
        dt = datetime.now(tz=UTC).astimezone()
        stype = ScheduleType.WEEKEND if dt.weekday() >= _WEEKEND_THRESHOLD else ScheduleType.WEEKDAY
        staff = self._table[stype]
        if old_staff not in staff:
            return False
        self._table[stype] = [new_staff if s == old_staff else s for s in staff]
        return True


InMemoryScheduleRepository = _InMemoryScheduleRepository


__all__ = ["InMemoryScheduleRepository"]
