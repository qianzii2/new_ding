# storage — 本地持久化适配器

> 适配 `corepkg.runtime.ports.Storage` 与 `Cache` 协议。

## 目录结构

```
storage/
├── __init__.py
├── cache.py        MemoryCache（进程内 dict，无 TTL）
├── ttl_cache.py    TtlCache（带 TTL + LRU）
├── file_storage.py JsonFileStorage（JSON 文件）
└── snapshots.py    SnapshotStore（DuckDB 快照）
```

## MemoryCache

进程内 dict，无 TTL：

```python
from adapters.storage import MemoryCache

cache = MemoryCache()
await cache.set("k", {"foo": "bar"})
val = await cache.get("k")
await cache.delete("k")
print(len(cache))
```

## TtlCache

带 TTL + LRU 驱逐：

```python
from adapters.storage import TtlCache, CacheHook, CacheStats

cache = TtlCache(
    default_ttl=3600.0,
    max_size=10_000,
)

await cache.set("k", "v", ttl=60)
print(await cache.get("k"))

stats = cache.get_stats()
print(stats.hits, stats.misses, stats.evictions_ttl, stats.evictions_lru)
```

## JsonFileStorage

JSON 文件持久化，原子写入：

```python
from adapters.storage import JsonFileStorage, StorageHook

storage = JsonFileStorage(storage_dir="./data")

await storage.save("meta", {"foo": "bar"})
data = await storage.load("meta")
await storage.delete("meta")
await storage.exists("meta")
```

## SnapshotStore

DuckDB 快照存储（爬虫数据 → 业务层只读）：

```python
from adapters.storage import SnapshotStore

store = SnapshotStore("./data/snapshots.db")

# 保存快照
meta = store.save(df, table_name="queue_status", source="dispatch_api")

# 加载最新
df, meta = store.load_latest("queue_status")

# 加载时间范围
records = store.load_range("queue_status", start_iso="2026-08-01", end_iso="2026-08-03")

# 清理旧版本
store.cleanup(table_name="queue_status", keep_latest=10)
```

## 选择指南

| 场景 | 推荐 |
| --- | --- |
| 进程内临时缓存，无需 TTL | `MemoryCache` |
| 进程内缓存，需要 TTL + LRU | `TtlCache` |
| 键值持久化 | `JsonFileStorage` |
| 爬虫 DataFrame 业务层只读 | `SnapshotStore` |

## 公共 API

```python
from adapters.storage import (
    MemoryCache, TtlCache, CacheEntry, CacheHook, CacheStats,
    JsonFileStorage, StorageHook,
    SnapshotStore, SnapshotMeta,
)
```
