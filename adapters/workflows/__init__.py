# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Workflows — Saga 持久化适配器.

Protocol:
    - SagaStore (本模块 base.py)
    - SagaStoreHook (SagaStore 生命周期钩子)

实现:
    - base.py          : SagaStore Protocol + SagaStoreHook
    - memory_store.py  : 进程内 dict 实现(测试用)
    - duckdb_store.py  : DuckDB 多 worker 并发生产实现(v1 首选)

服务:
    - history.py        : Saga 执行历史查询服务
    - notifier.py      : Saga 生命周期通知器
"""

from adapters.workflows.duckdb_store import DuckDbSagaStore
from adapters.workflows.history import SagaHistory, SagaRecord, SagaStats, StepRecord
from adapters.workflows.memory_store import MemorySagaStore
from adapters.workflows.notifier import SagaAlertPolicy, SagaNotifier, SagaNotifierGroup

# re-export protocols and exceptions
from .base import (
    SagaNotFoundError,
    SagaSerializationError,
    SagaStore,
    SagaStoreError,
    SagaStoreHook,
)

__all__ = [
    "DuckDbSagaStore",
    "MemorySagaStore",
    "SagaAlertPolicy",
    "SagaHistory",
    "SagaNotFoundError",
    "SagaNotifier",
    "SagaNotifierGroup",
    "SagaRecord",
    "SagaSerializationError",
    "SagaStats",
    "SagaStore",
    "SagaStoreError",
    "SagaStoreHook",
    "StepRecord",
]
