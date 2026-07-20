# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Schedule 领域模型 + Repository Protocol."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class ScheduleType(StrEnum):
    """排班类型枚举."""

    WEEKDAY = "weekday"
    WEEKEND = "weekend"


@dataclass(frozen=True)
class Schedule:
    """排班信息.

    Args:
        schedule_type: 排班类型.
        oncall_staff: 值班人员列表.
    """

    schedule_type: ScheduleType
    oncall_staff: list[str]


class ScheduleRepository(Protocol):
    """排班仓储接口."""

    async def get_today(self) -> Schedule:
        """获取今日排班.

        Returns:
            Schedule: 今日排班.
        """

    async def swap(self, old_staff: str, new_staff: str) -> bool:
        """换班.

        Args:
            old_staff: 原值班人.
            new_staff: 新值班人.

        Returns:
            bool: 是否成功.
        """


__all__ = ["Schedule", "ScheduleRepository", "ScheduleType"]
