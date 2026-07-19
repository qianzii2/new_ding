"""ScheduleService —— 纯业务规则,来自原 ``domain/services.py``。

只放无副作用的纯函数 / 格式化。
* schedule_type_for:datetime -> ScheduleType
* format_oncall:Schedule -> str
* validate_swap:str, str -> (bool, str)

ScheduleUseCase 在 ``usecase.py``。
"""
from __future__ import annotations

from datetime import datetime

from features.schedule.model import Schedule, ScheduleType


class ScheduleService:
    def schedule_type_for(self, dt: datetime | None = None) -> ScheduleType:
        dt = dt or datetime.now()
        return ScheduleType.WEEKEND if dt.weekday() >= 5 else ScheduleType.WEEKDAY

    def format_oncall(self, schedule: Schedule) -> str:
        # 统一格式化:list -> str,避免在 usecase 层重复拼接
        staff_str = "、".join(schedule.oncall_staff)
        return f"今日值班: {staff_str}\n有问题请直接 @ 他们"

    def validate_swap(self, old: str, new: str) -> tuple[bool, str]:
        if not old or not new:
            return False, "人员姓名不能为空"
        if old == new:
            return False, "调班人员不能相同"
        return True, ""


__all__ = ["ScheduleService"]