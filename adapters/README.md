# adapters — 具体实现适配器

> **依赖原则**: 本层可以依赖 `corepkg`（Platform 层），但不能依赖 `features`（业务层）。
>
> **性能关键路径走 `corecore`**：本目录下 6 个热路径模块的 Python 入口是 corecore Rust 实现的薄壳。**没有 Python fallback**，编译同 `corecore`（`maturin develop --release`）。详见 [`corecore/README.md`](../corecore/README.md) 的"adapters 性能加速"小节。

## 子模块


| 目录           | 说明                                                | 稳定性 |
| ------------ | ------------------------------------------------- | --- |
| `crawlers/`  | 外部网页爬虫：Playwright + 业务爬虫（Crawlee 风格 Registry）     | ★★☆ |
| `database/`  | 线上数据库查询：MySQL / PostgreSQL                        | ★★☆ |
| `messaging/` | 消息收发：钉钉 Bot / Stream / ERP WebSocket              | ★★☆ |
| `scheduler/` | 定时任务：Tick / Interval + 持久化 + 指标                   | ★★☆ |
| `storage/`   | 本地存储：MemoryCache / TtlCache / JSON 文件 / DuckDB 快照 | ★★☆ |
| `workflows/` | Saga 持久化：Store + History + Notifier               | ★★☆ |


## 设计目标

`adapters/` 是 Platform（`corepkg`）定义的所有 Protocol 的真实实现层：

- **核心策略**：可以替换（如换一个数据库、换一个 IM、换一个调度后端），但**接口形状不变**。
- **核心约束**：禁止依赖 `features/`；只能依赖 `corepkg/`。
- **核心模式**：每个子模块都暴露出稳定的 `__init__.py` 入口，便于上层通过 `from adapters.xxx import ...` 统一引用。



## 与 corepkg 的对接关系


| 子模块         | 实现的 Protocol / 协议                | 位置                                                 |
| ----------- | -------------------------------- | -------------------------------------------------- |
| `messaging` | `MessageChannel` / `EventStream` | `corepkg.runtime.ports`                            |
| `scheduler` | `Source` / `EventStream`         | `corepkg.runtime.source` / `corepkg.runtime.ports` |
| `storage`   | `Storage` / `Cache`              | `corepkg.runtime.ports`                            |
| `workflows` | `SagaStore` / `SagaStoreHook`    | `adapters.workflows.base`                          |


---



## crawlers/ — 外部网页爬虫

详见 `[crawlers/README.md](crawlers/README.md)`。设计参考 **Crawlee Python** 框架理念：

- **CrawlerRegistry** — 爬虫注册中心（统一管理 + 标签检索）
- **BaseCrawler** — 爬虫基类（统一接口 + 限流 / 重试 / 指标 / 代理）
- **派生子模块**：`dispatch`（调度系统）、`reports`（运营报表）

```python
from adapters.crawlers import CrawlerRegistry, DispatchCrawler, ReportDownloader

# 列出所有爬虫
for meta in CrawlerRegistry.list_all():
    print(f"{meta.name}: {meta.display_name}")

# 按标签筛选
for meta in CrawlerRegistry.list_by_tag("erp"):
    print(meta.name)

# 创建实例
crawler = CrawlerRegistry.create("dispatch", identities=[...])
```

---



## database/ — 线上数据库查询

详见 `[database/README.md](database/README.md)`。支持 **MySQL** 与 **PostgreSQL** 两种实现，统一套 `DbClient` 抽象。

```python
from adapters.database import MySqlClient, PostgreSqlClient, DbMetricsCollector

metrics = DbMetricsCollector()
client = MySqlClient(
    host="localhost",  # pragma: allowlist secret
    user="root",       # pragma: allowlist secret
    password="password",  # pragma: allowlist secret
    database="test",
    metrics=metrics,
)

# 查询
result = await client.query("SELECT * FROM users WHERE id = %s", (1,))

# 分页
paged = await client.query_page("SELECT * FROM users", None, page=1, page_size=20)

# 事务
await client.begin()
try:
    await client.execute("UPDATE ...")
    await client.commit()
except Exception:
    await client.rollback()
    raise
```

---



## messaging/ — 消息收发

详见 `[messaging/README.md](messaging/README.md)`。服务于三类角色：

- **钉钉 Bot**（`BotInstance`）— 主动发送（消息 / 图片 / 文件 / @人）
- **钉钉 Stream**（`DingtalkStreamSource`）— 接收钉钉服务器推送
- **ERP WebSocket**（`ErpInstance` + `ErpClientSource` / `ErpServerSource`）— 自研消息通道

```python
from adapters.messaging import BotInstance, DingtalkStreamSource, ErpInstance

# 钉钉 Bot
bot = BotInstance(
    name="order_bot",
    app_key="your_app_key",      # pragma: allowlist secret
    app_secret="your_app_secret",  # pragma: allowlist secret
    robot_code="robot_code",
    conversation_windows={"default": "open_id"},
    webhooks={"default": "https://your.webhook/hook"},
)

# 钉钉 Stream（用作 EventStream）
stream = DingtalkStreamSource(app_key=..., app_secret=...)  # pragma: allowlist secret
await source.start(dispatch_fn)

# ERP WebSocket
erp = ErpInstance(name="erp_a", ws_url="ws://your.erp/ws")
```

---



## scheduler/ — 定时任务

详见 `[scheduler/README.md](scheduler/README.md)`。技术层只负责"时间触发 → Envelope"，不涉及业务排班：

- **TickSource** — 每日 `HH:MM` 触发（支持日历排除）
- **IntervalSource** — 固定间隔触发（指数退避 + 失败重试）
- **SchedulerManager** — 统一启停、暂停 / 恢复
- **SchedulerPersistence** — 触发状态持久化（重启可恢复）
- **SchedulerMetricsCollector** — 指标采集 + 健康判定

```python
from adapters.scheduler import (
    TickSource, TickSpec, CalendarSpec,
    IntervalSource, IntervalTriggerSpec,
    SchedulerManager,
)

# 每日固定时间
tick = TickSource(
    ticks=[
        TickSpec(id="morning", at="08:00", env_type="job.morning"),
        TickSpec(
            id="workday",
            at="09:00",
            env_type="job.daily",
            calendar=CalendarSpec.weekdays_only(),
        ),
    ],
)

# 固定间隔
interval = IntervalSource(name="interval")
interval.add_task(
    IntervalTriggerSpec(
        id="heartbeat",
        interval_seconds=300,
        env_type="system.heartbeat",
    ),
)

# 统一管理
manager = SchedulerManager()
manager.add_source(tick)
manager.add_source(interval)
await manager.start(dispatch_fn)
```

---



## storage/ — 本地存储

详见 `[storage/README.md](storage/README.md)`。适配 `corepkg.runtime.ports.Storage` 与 `Cache` 协议：

- **MemoryCache** — 进程内 dict（无 TTL）
- **TtlCache** — 带 TTL + LRU 驱逐 + Hook
- **JsonFileStorage** — JSON 文件（原子写入 + Hook）
- **SnapshotStore** — DuckDB 快照（DataFrame 落盘）

```python
from adapters.storage import (
    MemoryCache, TtlCache, JsonFileStorage, SnapshotStore,
)

# 缓存（无 TTL）
cache = MemoryCache()
await cache.set("k", "v")
print(await cache.get("k"))

# 缓存（带 TTL + LRU）
ttl = TtlCache(default_ttl=3600, max_size=10_000)
await ttl.set("k", "v", ttl=60)

# 文件存储
fs = JsonFileStorage("./data")
await fs.save("meta", {"foo": "bar"})
print(await fs.load("meta"))

# DuckDB 快照
snap = SnapshotStore("./data/snapshots.db")
meta = snap.save(df, "queue_status", source="dispatch_api")
loaded_df, loaded_meta = snap.load_latest("queue_status")
```

---



## workflows/ — Saga 持久化

详见 `[workflows/README.md](workflows/README.md)`。为 `corepkg.orchestration.Saga` 提供持久化与可观测性：

- **SagaStore** — Saga 状态持久化（`MemorySagaStore` / `DuckDbSagaStore`）
- **SagaStoreHook** — 生命周期钩子
- **SagaHistory** — 历史查询 + 统计聚合
- **SagaNotifier / SagaNotifierGroup / SagaAlertPolicy** — 告警策略与多渠道通知

```python
from adapters.workflows import (
    DuckDbSagaStore, SagaHistory, SagaNotifier,
    SagaAlertPolicy, SagaNotifierGroup,
)

# 持久化
store = DuckDbSagaStore("saga.db")
record = await store.get("saga-123")

# 历史查询 + 统计
history = SagaHistory(store)
stats = await history.get_stats("order_process")
print(f"成功率: {stats.success_rate * 100:.1f}%")

# 告警
bot = ...  # BotInstance
notifier = SagaNotifier(
    bus=event_bus,
    bot=bot,
    channel="saga-alerts",
    notify_on=("failed", "compensate_failed"),
)
notifier.subscribe()
```

---



## 公共依赖


| 库                      | 用途                                     |
| ---------------------- | -------------------------------------- |
| `polars`               | Crawler / SnapshotStore 的 DataFrame 表达 |
| `aiofiles`             | `JsonFileStorage` 异步文件 IO              |
| `duckdb`               | `DuckDbSagaStore` / `SnapshotStore` 后端 |
| `playwright`           | `BaseCrawler` 浏览器自动化                   |
| `anyio`                | 调度循环、WebSocket I/O                     |
| `pymysql` / `aiomysql` | MySQL 同步 / 异步客户端                       |
| `asyncpg` / `psycopg`  | PostgreSQL 异步客户端                       |
| `requests`             | 通过浏览器代理出来的 HTTP 调用                     |


