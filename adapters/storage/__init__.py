# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Storage - 本地持久化适配器.

Protocol:
    - Storage (corepkg.runtime.ports)
    - Cache (corepkg.runtime.ports)

实现:
    - base.py       : 抽象基类
    - cache.py      : MemoryCache (进程内缓存)
    - file_storage.py: JsonFileStorage (JSON 文件)
    - snapshots.py  : SnapshotStore (DuckDB 快照)
"""

from adapters.storage.cache import MemoryCache
from adapters.storage.file_storage import JsonFileStorage
from adapters.storage.snapshots import SnapshotMeta, SnapshotStore

__all__ = [
    "JsonFileStorage",
    "MemoryCache",
    "SnapshotMeta",
    "SnapshotStore",
]
