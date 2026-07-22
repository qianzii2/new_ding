# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Workflows — Saga 持久化适配器.

Protocol:
    - SagaStore (本模块 base.py)

实现:
    - base.py          : SagaStore Protocol
    - memory_store.py  : 进程内 dict 实现（测试用）
    - sqlite_store.py  : SQLite 单进程生产实现
"""

from adapters.workflows.memory_store import MemorySagaStore
from adapters.workflows.sqlite_store import SqliteSagaStore

# re-export protocol
from .base import SagaStore

__all__ = [
    "MemorySagaStore",
    "SagaStore",
    "SqliteSagaStore",
]
