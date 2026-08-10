# adapters — 具体实现适配器

> **依赖原则**: 本层可以依赖 `corepkg`（Platform 层），但不能依赖 `features`（业务层）。
> 性能关键路径走 `corecore` Rust 实现。

## 子模块

| 目录 | 说明 |
| --- | --- |
| `crawlers/` | 外部网页爬虫：Playwright + 业务爬虫 |
| `database/` | 线上数据库查询：MySQL / PostgreSQL |
| `messaging/` | 消息收发：钉钉 Bot / Stream / ERP WebSocket |
| `scheduler/` | 定时任务：Tick / Interval + 持久化 + 指标 |
| `storage/` | 本地存储：MemoryCache / TtlCache / JSON 文件 / DuckDB 快照 |
| `workflows/` | Saga 持久化：Store + History + Notifier |
| `audit/` | 审计日志：JSONL 文件落盘 |

## crawlers/ — 外部网页爬虫

设计参考 **Crawlee Python** 框架理念：

```python
from adapters.crawlers import CrawlerRegistry, DispatchCrawler, ReportDownloader

# 列出所有爬虫
for meta in CrawlerRegistry.list_all():
    print(f"{meta.name}: {meta.display_name}")

# 创建实例
crawler = CrawlerRegistry.create("dispatch", identities=[...])
```

详见 [`crawlers/README.md`](crawlers/README.md)

## database/ — 线上数据库查询

支持 **MySQL** 与 **PostgreSQL**：

```python
from adapters.database import MySqlClient, PostgreSqlClient

client = MySqlClient(host="localhost", user="root", password="pass", database="test")
result = await client.query("SELECT * FROM users WHERE id = %s", (1,))
```

详见 [`database/README.md`](database/README.md)

## messaging/ — 消息收发

```python
from adapters.messaging import BotInstance, DingtalkStreamSource, ErpInstance

# 钉钉 Bot
bot = BotInstance(name="order_bot", app_key="...", app_secret="...", robot_code="...")

# 钉钉 Stream
stream = DingtalkStreamSource(app_key=..., app_secret=...)

# ERP WebSocket
erp = ErpInstance(name="erp_a", ws_url="ws://your.erp/ws")
```

详见 [`messaging/README.md`](messaging/README.md)

## scheduler/ — 定时任务

```python
from adapters.scheduler import TickSource, IntervalSource, SchedulerManager

tick = TickSource(ticks=[
    TickSpec(id="morning", at="08:00", env_type="job.morning"),
])

interval = IntervalSource(name="interval")
interval.add_task(IntervalTriggerSpec(id="heartbeat", interval_seconds=300, env_type="system.heartbeat"))

manager = SchedulerManager()
manager.add_source(tick)
manager.add_source(interval)
await manager.start(dispatch_fn)
```

详见 [`scheduler/README.md`](scheduler/README.md)

## storage/ — 本地存储

```python
from adapters.storage import MemoryCache, TtlCache, JsonFileStorage, SnapshotStore

# 内存缓存
cache = MemoryCache()
await cache.set("k", "v")

# TTL + LRU
ttl = TtlCache(default_ttl=3600, max_size=10_000)

# JSON 文件
fs = JsonFileStorage("./data")
await fs.save("meta", {"foo": "bar"})

# DuckDB 快照
snap = SnapshotStore("./data/snapshots.db")
```

详见 [`storage/README.md`](storage/README.md)

## workflows/ — Saga 持久化

```python
from adapters.workflows import DuckDbSagaStore, SagaHistory, SagaNotifier

store = DuckDbSagaStore("saga.db")
history = SagaHistory(store)
stats = await history.get_stats("order_process")
```

详见 [`workflows/README.md`](workflows/README.md)

## audit/ — 审计日志

`AuditFileSink` 订阅 `AuditLogRaised` 事件，落 JSONL 文件。

详见 `adapters/audit/file_sink.py`
