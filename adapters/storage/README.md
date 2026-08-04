# storage — 本地持久化适配器

> 适配 `corepkg.runtime.ports.Storage` 与 `Cache` 协议。
> 提供 4 种实现：进程内 dict / TTL+LRU / JSON 文件 / DuckDB 快照。

## 目录结构

```
storage/
├── __init__.py       统一出口
├── base.py           协议抽象（保留位协议 re-export）
├── cache.py          MemoryCache（进程内 dict，无 TTL）
├── ttl_cache.py      TtlCache（带 TTL + LRU + Hook）
├── file_storage.py   JsonFileStorage（JSON 文件，原子写入 + Hook）
└── snapshots.py      SnapshotStore（DuckDB 快照）
```

## 实现协议

| 实现 | 协议 | 位置 |
| --- | --- | --- |
| `MemoryCache` | `Cache` | `corepkg.runtime.ports` |
| `TtlCache` | `Cache` | `corepkg.runtime.ports` |
| `JsonFileStorage` | `Storage` | `corepkg.runtime.ports` |
| `SnapshotStore` | （非协议，纯 DuckDB） | — |

## MemoryCache

最小实现：进程内 dict，无 TTL、无 Hook。

```python
from adapters.storage import MemoryCache

cache = MemoryCache()
await cache.set("k", {"foo": "bar"})
val = await cache.get("k")
await cache.delete("k")
await cache.clear()
print(len(cache))  # 当前条目数
```

适用场景：单请求生命周期、不需要持久化。

## TtlCache

带 TTL + LRU 驱逐 + Hook 的内存缓存。

```python
from adapters.storage import TtlCache, CacheHook, CacheStats

cache = TtlCache(
    default_ttl=3600.0,          # 默认 1 小时
    max_size=10_000,             # 上限（None = 不限）
)

# Hook
class CountHook:
    async def on_before_set(self, key, value):
        return None  # 不替换,保持原 key/value

    async def on_after_get(self, key, value):
        return None  # 不替换返回值

    async def on_evict(self, key, value, reason):
        # reason: "ttl" | "lru" | "manual"
        ...

cache.add_hook(CountHook())

# 用法
await cache.set("k", "v", ttl=60)
print(await cache.get("k"))     # 命中
await cache.delete("k")
await cache.clear()

# 统计
stats: CacheStats = cache.get_stats()
print(stats.hits, stats.misses, stats.evictions_ttl, stats.evictions_lru)

print(len(cache))
```

特性：

- `_lock` 串行化所有读写
- 过期检查在 `get` / `set` 路径上做
- LRU 驱逐按 `(last_access, access_count)` 双重排序
- `_call_after_get` 支持 hook 链 + 构造函数回调（向后兼容）

依赖：`anyio`。

## JsonFileStorage

基于 `aiofiles` 的 JSON 文件持久化，**原子写入** + Hook。

```python
from adapters.storage import JsonFileStorage, StorageHook

storage = JsonFileStorage(
    storage_dir="./data",
    on_before_save=lambda k, v: None,  # 旧 API,推荐 add_hook
)

# 基本 API
await storage.save("meta", {"foo": "bar"})
data = await storage.load("meta")
await storage.delete("meta")
await storage.exists("meta")

# Hook
class AuditHook:
    async def on_before_save(self, key, data):
        # 返回 (new_key, new_data) 替换;返回 None 保持原值
        return None

    async def on_after_save(self, key, data):
        # 通知外部
        ...

storage.add_hook(AuditHook())
```

特性：

- 写入采用 **wirte → rename** 原子操作（不会半写）
- `_lock` 串行化所有写入
- 旧 `on_before_save` / `on_after_save` 构造函数参数保留，向后兼容

依赖：`pip install aiofiles`

## SnapshotStore

DuckDB 快照存储，专门为"爬虫数据 → 业务层只读"这一场景设计。

```python
from adapters.storage import SnapshotStore, SnapshotMeta

store = SnapshotStore("./data/snapshots.db")

# 保存快照
meta = store.save(
    df,
    table_name="queue_status",
    source="dispatch_api",
    identity="调度",
    date_from="2026-08-01",
    date_to="2026-08-03",
    extra={"note": "demo"},
)
print(meta.fetched_at)

# 加载最新快照
df, meta = store.load_latest("queue_status")
df, meta = store.load_latest("queue_status", source="dispatch_api", limit=1000)

# 加载时间范围内的快照
records = store.load_range(
    "queue_status",
    start_iso="2026-08-01T00:00:00",
    end_iso="2026-08-03T23:59:59",
    source="dispatch_api",
)

# 列出所有表
tables = store.list_tables()

# 列出版本
versions = store.list_versions("queue_status")

# 清理旧版本
removed = store.cleanup(table_name="queue_status", keep_latest=10)
```

`SnapshotMeta` 字段：

```python
@dataclass
class SnapshotMeta:
    source: str             # 来源标识
    table_name: str         # 业务表名
    identity: str           # 爬虫身份
    fetched_at: str         # 抓取时间（ISO）
    date_from: str | None   # 数据起始日期
    date_to: str | None     # 数据截止日期
    extra: dict[str, Any]   # 额外元数据
```

特性：

- 表名规则严格校验：`^[a-zA-Z_][a-zA-Z0-9_]{0,127}$`（防止 SQL 注入到 DuckDB DDL）
- 内部快照表名 = `{table_name}_{ts(替换 : → -, . → _)}_{8位 UUID}`，避免同一秒内的冲突
- 写入在 `BEGIN TRANSACTION` 内，最后 `COMMIT` / `ROLLBACK`
- DataFrame 写入自动附加 `_snapshot_at` / `_source` / `_identity` 三列
- `load_latest` 支持按 `source` 过滤 + `limit` 裁剪
- `load_range` 按 `fetched_at` 过滤（不是 `date_from` / `date_to`）

依赖：`pip install duckdb polars`

## 选择指南

| 场景 | 推荐 |
| --- | --- |
| 进程内临时缓存，无需 TTL | `MemoryCache` |
| 进程内缓存，需要 TTL + LRU 监控 | `TtlCache` |
| 进程重启后仍需保留，键值结构 | `JsonFileStorage` |
| 爬虫产出的 DataFrame 业务层只读 | `SnapshotStore` |
| 跨进程共享 | `JsonFileStorage`（文件） / `SnapshotStore`（DuckDB） |

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 添加 Redis 后端 | 实现 `corepkg.runtime.ports.Storage` |
| 自定义缓存淘汰策略 | 继承 `TtlCache` 覆盖 `_evict_lru` |
| 集成业务通知 | `TtlCache` / `JsonFileStorage` 的 Hook |
| 快照按 `date_from/date_to` 过滤 | `SnapshotStore.load_range`（当前只按 `fetched_at`） |
| 快照版本迁移 | `SnapshotMeta.extra` + 自定义逻辑 |
