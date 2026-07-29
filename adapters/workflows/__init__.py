# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Workflows — Saga 持久化适配器.

Protocol:
    - SagaStore (本模块 base.py)

实现:
    - base.py          : SagaStore Protocol
    - memory_store.py  : 进程内 dict 实现（测试用）
    - duckdb_store.py  : DuckDB 多 worker 并发生产实现（v1 首选）
"""

from adapters.workflows.duckdb_store import DuckDbSagaStore
from adapters.workflows.memory_store import MemorySagaStore

# re-export protocol
from .base import SagaStore

__all__ = [
    "DuckDbSagaStore",
    "MemorySagaStore",
    "SagaStore",
]
