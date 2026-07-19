"""Schedule 领域模型 + Repository Protocol。"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class ScheduleType(str, Enum):
    WEEKDAY = "weekday"
    WEEKEND = "weekend"


@dataclass(frozen=True)
class Schedule:
    schedule_type: ScheduleType
    oncall_staff: list[str]


class ScheduleRepository(Protocol):
    async def get_today(self) -> Schedule: ...
    async def swap(self, old_staff: str, new_staff: str) -> bool: ...


__all__ = ["Schedule", "ScheduleType", "ScheduleRepository"]