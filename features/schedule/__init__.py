# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""schedule feature - 排班能力聚合..

子模块:
- model.py        Schedule + ScheduleType + ScheduleRepository Protocol
- repository.py   InMemoryScheduleRepository(测试/进程内默认实现)
- services.py     ScheduleService(纯业务规则)
- usecase.py      ScheduleUseCase(应用层用例,持 repo + service)
- handlers/       urgent / oncall / swap 命令处理(@handler)
"""

from features.schedule.handlers import oncall as schedule_oncall
from features.schedule.handlers import swap as schedule_swap
from features.schedule.handlers import urgent as schedule_urgent
from features.schedule.model import Schedule, ScheduleRepository, ScheduleType
from features.schedule.repository import InMemoryScheduleRepository
from features.schedule.services import ScheduleService
from features.schedule.usecase import ScheduleUseCase

__all__ = [
    "InMemoryScheduleRepository",
    "Schedule",
    "ScheduleRepository",
    "ScheduleService",
    "ScheduleType",
    "ScheduleUseCase",
    "schedule_oncall",
    "schedule_swap",
    "schedule_urgent",
]
