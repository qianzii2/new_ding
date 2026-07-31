# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Scheduler — 定时任务适配器.

Protocol:
    - EventStream (corepkg.runtime.ports)
    - Source (corepkg.runtime.source)

实现:
    - base.py  : 调度基类、CalendarSpec、触发器规格
    - tick.py  : 本地 HH:MM 定时触发器
    - interval.py : 固定间隔触发器
    - manager.py  : 统一调度管理器
    - persistence.py : 调度状态持久化
    - metrics.py : 触发指标收集

设计原则:
    - 技术层职责: 仅负责"时间触发 → Envelope",不涉及业务逻辑
    - 与 features.schedule 业务排班正交
    - 可对接 corepkg.runtime.ports.Storage 实现持久化
"""

from adapters.scheduler.base import (
    CalendarSpec,
    DailyTriggerSpec,
    IntervalTriggerSpec,
    SchedulerSource,
    TriggerMode,
    TriggerSpec,
)
from adapters.scheduler.interval import (
    IntervalSource,
    IntervalTask,
    IntervalTriggerSpec as IntervalTriggerSpecExport,
)
from adapters.scheduler.manager import SchedulerManager
from adapters.scheduler.metrics import (
    SchedulerMetrics,
    SchedulerMetricsCollector,
    TriggerMetrics,
)
from adapters.scheduler.persistence import (
    SchedulerPersistence,
    SchedulerState,
    TriggerRecord,
)
from adapters.scheduler.tick import TickSource, TickSpec

__all__ = [
    # 基类和规格
    "CalendarSpec",
    "DailyTriggerSpec",
    "IntervalTriggerSpec",
    "SchedulerSource",
    "TriggerMode",
    "TriggerSpec",
    # TickSource
    "TickSource",
    "TickSpec",
    # IntervalSource
    "IntervalSource",
    "IntervalTask",
    # Manager
    "SchedulerManager",
    # Persistence
    "SchedulerPersistence",
    "SchedulerState",
    "TriggerRecord",
    # Metrics
    "SchedulerMetrics",
    "SchedulerMetricsCollector",
    "TriggerMetrics",
]
