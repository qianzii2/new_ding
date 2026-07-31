# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ScheduleService - 纯业务规则,来自原 ``domain/services.py``.

只放无副作用的纯函数 / 格式化.
* schedule_type_for:datetime -> ScheduleType
* format_oncall:Schedule -> str
* validate_swap:str, str -> (bool, str)

ScheduleUseCase 在 ``usecase.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime

from features.schedule.model import Schedule, ScheduleType

# 周末判断阈值 (weekday() 返回 0-6, 5=周六, 6=周日)
_WEEKEND_THRESHOLD = 5


class ScheduleService:
    """排班业务服务."""

    @staticmethod
    def schedule_type_for(dt: datetime | None = None) -> ScheduleType:
        """获取排班类型.

        Args:
            dt: 可选, 日期时间; 默认使用当前时间.

        Returns:
            ScheduleType: 排班类型.
        """
        dt = dt or datetime.now(tz=UTC).astimezone()
        return ScheduleType.WEEKEND if dt.weekday() >= _WEEKEND_THRESHOLD else ScheduleType.WEEKDAY

    @staticmethod
    def format_oncall(schedule: Schedule) -> str:
        """格式化值班信息.

        Args:
            schedule: 排班.

        Returns:
            str: 格式化的值班信息.
        """
        staff_str = "、".join(schedule.oncall_staff)
        return f"今日值班: {staff_str}\n有问题请直接 @ 他们"

    @staticmethod
    def validate_swap(old: str, new: str) -> tuple[bool, str]:
        """验证换班请求.

        Args:
            old: 原值班人.
            new: 新值班人.

        Returns:
            tuple[bool, str]: (是否有效, 错误消息).
        """
        if not old or not new:
            return False, "人员姓名不能为空"
        if old == new:
            return False, "调班人员不能相同"
        return True, ""


__all__ = ["ScheduleService"]
