# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapters - 具体实现适配器.

> **依赖原则**: 本层可以依赖 `corepkg` (Platform 层),但不能依赖 `features` (业务层).

## 子模块

| 目录 | 说明 | 稳定性 |
| --- | --- | --- |
| `crawlers/` | 外部网页爬虫: Playwright + 业务爬虫 | ★★☆ |
| `database/` | 线上数据库查询: MySQL/PG 等 | ★☆☆ |
| `messaging/` | 消息收发: 钉钉 / ERP | ★★☆ |
| `scheduler/` | 定时任务: 本地 HH:MM 触发器 | ★★☆ |
| `storage/` | 本地存储: Cache / File / DuckDB 快照 | ★★☆ |
| `workflows/` | Saga 持久化: Store + History + Notifier | ★★☆ |
"""

# crawlers
from adapters.crawlers import (
    DispatchCrawler,
    DispatchSession,
    IdentityConfig,
    ReportConfig,
    ReportDownloader,
    fetch_daily_touch,
    fetch_login_skill_ids,
    fetch_queue_status,
    fetch_touch_records,
)

# database
from adapters.database import DbClient, DbResult

# messaging
from adapters.messaging import (
    BotInstance,
    DingtalkStreamSource,
    DingtalkToken,
    ErpClientSource,
    ErpInstance,
    ErpServerSource,
)

# scheduler
from adapters.scheduler import (
    CalendarSpec,
    IntervalSource,
    IntervalTriggerSpec,
    SchedulerManager,
    SchedulerMetricsCollector,
    SchedulerPersistence,
    TickSource,
    TickSpec,
)

# storage
from adapters.storage import (
    JsonFileStorage,
    MemoryCache,
    SnapshotMeta,
    SnapshotStore,
)

# workflows
from adapters.workflows import (
    DuckDbSagaStore,
    MemorySagaStore,
    SagaStore,
    SagaStoreHook,
    SagaHistory,
    SagaRecord,
    SagaStats,
    StepRecord,
    SagaNotifier,
    SagaNotifierGroup,
    SagaAlertPolicy,
)

__all__ = [
    "BotInstance",
    "CalendarSpec",
    "DbClient",
    "DbResult",
    "DingtalkStreamSource",
    "DingtalkToken",
    "DispatchCrawler",
    "DispatchSession",
    "DuckDbSagaStore",
    "ErpClientSource",
    "ErpInstance",
    "ErpServerSource",
    "IdentityConfig",
    "IntervalSource",
    "IntervalTriggerSpec",
    "JsonFileStorage",
    "MemoryCache",
    "MemorySagaStore",
    "ReportConfig",
    "ReportDownloader",
    "SagaAlertPolicy",
    "SagaHistory",
    "SagaNotifier",
    "SagaNotifierGroup",
    "SagaRecord",
    "SagaStats",
    "SagaStore",
    "SagaStoreHook",
    "SchedulerManager",
    "SchedulerMetricsCollector",
    "SchedulerPersistence",
    "SnapshotMeta",
    "SnapshotStore",
    "StepRecord",
    "TickSource",
    "TickSpec",
    "fetch_daily_touch",
    "fetch_login_skill_ids",
    "fetch_queue_status",
    "fetch_touch_records",
]
