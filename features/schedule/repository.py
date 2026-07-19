"""InMemoryScheduleRepository —— 进程内实现。"""
from __future__ import annotations

from datetime import datetime

from features.schedule.model import Schedule, ScheduleRepository, ScheduleType


class InMemoryScheduleRepository(ScheduleRepository):
    def __init__(self) -> None:
        self._table: dict[ScheduleType, list[str]] = {
            ScheduleType.WEEKDAY: ["张三", "李四"],
            ScheduleType.WEEKEND: ["王五"],
        }

    async def get_today(self) -> Schedule:
        dt = datetime.now()
        stype = ScheduleType.WEEKEND if dt.weekday() >= 5 else ScheduleType.WEEKDAY
        return Schedule(schedule_type=stype, oncall_staff=list(self._table[stype]))

    async def swap(self, old: str, new: str) -> bool:
        for stype, staff in self._table.items():
            if old in staff:
                self._table[stype] = [new if s == old else s for s in staff]
                return True
        return False


__all__ = ["InMemoryScheduleRepository"]