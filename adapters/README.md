# adapters — 具体实现适配器

> **依赖原则**: 本层可以依赖 `corepkg`（Platform 层），但不能依赖 `features`（业务层）。

## 子模块


| 目录           | 说明                            | 稳定性 |
| ------------ | ----------------------------- | --- |
| `crawlers/`  | 外部网页爬虫：Playwright + 业务爬虫      | ★★☆ |
| `database/`  | 线上数据库查询：MySQL                 | ★☆☆ |
| `messaging/` | 消息收发：钉钉 / ERP                 | ★★☆ |
| `scheduler/` | 定时任务：本地 HH:MM 触发器             | ★★☆ |
| `storage/`   | 本地存储：Cache / File / DuckDB 快照 | ★★☆ |
| `workflows/` | Saga 持久化                      | ★☆☆ |


---

## crawlers/ — 外部网页爬虫

设计参考 **Crawlee Python** 框架理念：

- **CrawlerRegistry**: 爬虫注册中心，统一管理所有爬虫
- **BaseCrawler**: 爬虫基类，统一定义接口

```
__init__.py      统一出口
base.py          CrawlerRegistry + BaseCrawler + IdentityConfig
dispatch.py      调度系统爬虫 (内部系统) [已注册]
reports.py       运营平台报表下载 (内部系统) [已注册]
```



### CrawlerRegistry 爬虫中心

```python
from adapters.crawlers import CrawlerRegistry

# 列出所有爬虫
for meta in CrawlerRegistry.list_all():
    print(f"{meta.name}: {meta.display_name}")

# 按标签筛选
for meta in CrawlerRegistry.list_by_tag("erp"):
    print(meta.name)

# 创建爬虫实例
crawler = CrawlerRegistry.create("dispatch", identities=[...])
```



### 自定义爬虫

```python
from adapters.crawlers import BaseCrawler, CrawlerRegistry, IdentityConfig


@CrawlerRegistry.register(
    name="my_spider",
    display_name="我的爬虫",
    tags=["test", "demo"],
)
class MyCrawler(BaseCrawler):
    name = "my_spider"

    async def _do_login(self, inst):
        # 自定义登录逻辑
        pass


# 使用
crawler = CrawlerRegistry.create("my_spider", identities=[...])
```



### PlaywrightCrawler

```python
from adapters.crawlers import PlaywrightCrawler

crawler = PlaywrightCrawler(timeout=30000, headless=True, stealth=True)
html = await crawler.fetch("https://example.com")
elements = await crawler.parse(html, ".product-item")
screenshot = await crawler.screenshot("https://example.com")
```



### DispatchCrawler

```python
from adapters.crawlers import CrawlerRegistry, IdentityConfig

identities = [
    IdentityConfig(
        name="调度",
        login_url="http://{{DISPATCH_HOST}}/cs/login.html",
        ...
    )
]

# 通过 Registry
crawler = CrawlerRegistry.create("dispatch", identities=identities)
session = await crawler.ensure_session()
df = crawler.fetch_queue_status(["2410161517348874", ...])

# 直接使用
from adapters.crawlers import DispatchCrawler
crawler = DispatchCrawler(identities=identities)
```



### ReportDownloader

```python
from adapters.crawlers import CrawlerRegistry, IdentityConfig

identities = [
    IdentityConfig(name="报表下载", login_url=PLATFORM_URL, ...)
]

crawler = CrawlerRegistry.create("reports", identities=identities)
df = await crawler.download("03客服代表工作量", days_ago=1)
```

---



## database/ — 线上数据库查询

```
__init__.py      统一出口
base.py          DbClient 抽象基类（不常改动）
mysql_impl.py    MySQL 实现
```



### DbClient

```python
from adapters.database import MySqlClient

client = MySqlClient(
    host="localhost",  # pragma: allowlist secret
    user="root",  # pragma: allowlist secret
    password="password",  # pragma: allowlist secret
    database="test",
)
result = await client.query("SELECT * FROM users WHERE id = %s", (1,))
```

---



## messaging/ — 消息收发

```
__init__.py      统一出口
base.py          抽象基类（不常改动）
dingtalk_bot.py  钉钉 Bot SDK 适配器
dingtalk_token.py 钉钉 AccessToken 管理
dingtalk_stream.py 钉钉 Stream 消息源
erp_ws.py        ERP WebSocket Peer
erp_client.py    ERP WebSocket 客户端消息源
erp_server.py    ERP WebSocket 服务端消息源
```



### BotInstance（钉钉 SDK）

```python
from adapters.messaging import BotInstance

bot = BotInstance(
    name="order_bot",
    app_key="your_app_key",  # pragma: allowlist secret
    app_secret="your_app_secret",  # pragma: allowlist secret
    robot_code="robot_code",
    conversation_windows={"default": "open_id"},
    webhooks={"default": "https://your.webhook/hook"},
)
```



### DingtalkToken（自动刷新）

```python
from adapters.messaging import DingtalkToken

token = DingtalkToken(app_key="key", app_secret="secret")
access_token = await token.get_token()
```



### ErpInstance（WebSocket 客户端）

```python
from adapters.messaging import ErpInstance

erp = ErpInstance(
    name="erp_a",
    ws_url="ws://your.erp/ws",
)
```

---



## scheduler/ — 定时任务

```
__init__.py       统一出口
base.py           抽象基类、日历排除规则
tick.py           本地 HH:MM 定时触发器
interval.py       固定间隔触发器
manager.py        统一调度管理器
persistence.py    调度状态持久化
metrics.py        触发指标收集
```



### TickSource

```python
from adapters.scheduler import TickSource, TickSpec, CalendarSpec

# 基础用法
source = TickSource(
    ticks=[
        TickSpec(id="morning", at="08:00", env_type="job.morning"),
        TickSpec(id="night", at="22:00", env_type="job.night"),
    ]
)

# 带日历排除（只在工作日触发）
source = TickSource(
    ticks=[
        TickSpec(
            id="daily",
            at="09:00",
            env_type="job.daily",
            calendar=CalendarSpec.weekdays_only(),
        )
    ]
)
```



### IntervalSource

```python
from adapters.scheduler import IntervalSource, IntervalTriggerSpec

source = IntervalSource(name="interval")
source.add_task(
    IntervalTriggerSpec(
        id="heartbeat",
        interval_seconds=300,  # 5 分钟
        jitter_seconds=10,     # ±10 秒抖动
        env_type="system.heartbeat",
    )
)
```



### SchedulerManager

```python
from adapters.scheduler import SchedulerManager, TickSource, IntervalSource

manager = SchedulerManager()
manager.add_source(TickSource(name="tick"))
manager.add_source(IntervalSource(name="interval"))

# 统一启停
await manager.start(dispatch_fn)
await manager.stop()

# 动态管理
manager.pause_source("tick")
manager.resume_source("tick")
```



### SchedulerPersistence

```python
from adapters.scheduler import SchedulerPersistence
from adapters.storage import JsonFileStorage

storage = JsonFileStorage("./data")
persist = SchedulerPersistence(storage)

# 记录触发
await persist.record_fire("task1", success=True)

# 检查是否应该触发
should_fire = await persist.should_fire("task1", max_per_day=5)
```



### SchedulerMetricsCollector

```python
from adapters.scheduler import SchedulerMetricsCollector

collector = SchedulerMetricsCollector("my_scheduler")
collector.register_task("task1")
collector.record_fire("task1", success=True)

# 获取指标
metrics = collector.get_metrics()
unhealthy = collector.get_unhealthy_tasks()

# Prometheus 格式导出
prom_output = collector.export_prometheus()
```

---



## storage/ — 本地存储

```
__init__.py      统一出口
base.py          抽象基类（不常改动）
cache.py         MemoryCache（进程内内存缓存）
file_storage.py  JsonFileStorage（JSON 文件）
snapshots.py     SnapshotStore（DuckDB 快照）
```



### Storage

```python
from adapters.storage import JsonFileStorage, MemoryCache

storage = JsonFileStorage("./data")
await storage.save("key", {"foo": "bar"})
data = await storage.load("key")

cache = MemoryCache()
await cache.set("key", "value")
val = await cache.get("key")
```



### SnapshotStore

```python
from adapters.storage import SnapshotStore

store = SnapshotStore("./data/snapshots.db")
meta = store.save(df, "queue_status", source="dispatch_api", identity="调度")
df, meta = store.load_latest("queue_status")
```

---



## workflows/ — Saga 持久化

```
__init__.py      统一出口
base.py          SagaStore Protocol + SagaStoreHook
memory_store.py  MemorySagaStore（测试用）
duckdb_store.py  DuckDbSagaStore（多 worker 并发生产，v1 首选）
history.py       SagaHistory（执行历史查询服务）
notifier.py      SagaNotifier（生命周期通知器）
```



### SagaStore Protocol

```python
from adapters.workflows import MemorySagaStore, DuckDbSagaStore

store: SagaStore = MemorySagaStore()  # 测试
store: SagaStore = DuckDbSagaStore("saga.db")  # 多 worker 并发生产
```



### SagaStore 方法扩展

```python
from adapters.workflows import DuckDbSagaStore

store = DuckDbSagaStore("saga.db")

# 基本方法
await store.put(saga_id, workflow_name, steps)
await store.get(saga_id)
await store.list_by_status("running")

# 扩展方法
await store.list_running()              # 运行中的 Saga
await store.list_failed()               # 失败的 Saga
await store.delete(saga_id)             # 删除 Saga
await store.exists(saga_id)             # 检查是否存在
await store.list_by_workflow("order")   # 按工作流查询
await store.list_recent(limit=100)      # 最近 Saga
await store.cleanup(max_age_seconds=86400)  # 清理过期 Saga
```



### SagaStoreHook

```python
from adapters.workflows import DuckDbSagaStore, SagaStoreHook

class MyHook:
    async def before_put(self, saga_id, workflow_name, steps):
        print(f"About to persist: {saga_id}")

    async def after_put(self, saga_id, workflow_name, steps):
        print(f"Persisted: {saga_id}")

store = DuckDbSagaStore("saga.db", hooks=[MyHook()])
```



### SagaHistory

```python
from adapters.workflows import SagaHistory, DuckDbSagaStore

store = DuckDbSagaStore("saga.db")
history = SagaHistory(store)

# 查询单条
record = await history.get("saga-123")

# 按工作流查询
recent = await history.list_by_workflow("order_process", limit=50)

# 时间范围查询
from datetime import datetime, timedelta, UTC
yesterday = datetime.now(tz=UTC) - timedelta(days=1)
recent_failures = await history.list_by_time_range(
    start=yesterday,
    end=datetime.now(tz=UTC),
    status_filter="failed",
)

# 统计聚合
stats = await history.get_stats("order_process")
print(f"Success rate: {stats.success_rate * 100:.1f}%")
```



### SagaNotifier

```python
from adapters.workflows import SagaNotifier

notifier = SagaNotifier(
    bus=event_bus,
    bot=dingtalk_bot,
    channel="saga-alerts",
    notify_on=["failed", "compensate_failed"],  # 只通知失败
)

# 订阅通知
notifier.subscribe()

# 或使用上下文管理器
async with SagaNotifier(bus, bot) as n:
    await saga.run(env)
```

