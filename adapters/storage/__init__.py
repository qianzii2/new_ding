# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Storage - 本地持久化适配器.

Protocol (定义在 corepkg.runtime.ports):
    - Storage: 文件/键值存储协议,save/load/delete 三方法
    - Cache: 内存缓存协议,Redis 风格 get/set/delete

实现:
    - cache.py       : MemoryCache (进程内缓存,无 TTL)
    - ttl_cache.py   : TtlCache (带 TTL 的内存缓存,支持 LRU 驱逐和 Hook)
    - file_storage.py: JsonFileStorage (JSON 文件,原子写入+Hook)
    - snapshots.py   : SnapshotStore (DuckDB 快照)

Storage 和 Cache 是两个独立的 Protocol,业务方按场景选择:
- 跨进程/持久化 → Storage (save/load/delete)
- 进程内缓存 → Cache (get/set/delete)
"""

from adapters.storage.cache import MemoryCache
from adapters.storage.file_storage import JsonFileStorage, StorageHook
from adapters.storage.snapshots import SnapshotMeta, SnapshotStore
from adapters.storage.ttl_cache import CacheEntry, CacheHook, CacheStats, TtlCache

__all__ = [
    "CacheEntry",
    "CacheHook",
    "CacheStats",
    "JsonFileStorage",
    "MemoryCache",
    "SnapshotMeta",
    "SnapshotStore",
    "StorageHook",
    "TtlCache",
]
