# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Adapters workflows — Saga 持久化实现。.

子模块:
- protocol.py    SagaStore Protocol(契约;由 platform.crosscutting 引用,这里仅 re-export)
- memory_store.py 进程内存版(测试用)
- sqlite_store.py 单进程生产用
"""

from adapters.workflows.memory_store import MemorySagaStore
from adapters.workflows.protocol import SagaStore as SagaStore
from adapters.workflows.sqlite_store import SqliteSagaStore

# SagaStore 是 SagaStoreProtocol 的别名,方便用户导入
__all__ = [
    "MemorySagaStore",
    "SagaStore",
    "SqliteSagaStore",
]
