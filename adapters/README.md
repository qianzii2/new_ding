# adapters — 具体实现适配器

> **依赖原则**：本层可以依赖 `corepkg`（Platform 层），但不能依赖 `features`（业务层）。

## 子模块

| 目录 | 说明 | 稳定性 |
| --- | --- | --- |
| `messaging/` | 消息收发：钉钉 / ERP / Tick | ★★☆ |
| `persistence/` | 爬虫 / 文件存储 / 缓存 | ★☆☆ |
| `workflows/` | Saga 持久化 | ★☆☆ |

## messaging/ — 消息收发

```
dingtalk_bot.py    BotInstance — 钉钉 SDK + Webhook 双向发消息（支持 @）
dingtalk_token.py  DingtalkToken — oauth2 自动刷新 access_token
erp_ws.py         ErpInstance — WebSocket 客户端发送
dingtalk_stream.py DingtalkStreamSource — 钉钉 Stream 模式消息源
erp_server.py     ErpServerSource — FastAPI WebSocket Server
erp_client.py     ErpClientSource — WS Client + ReconnectFSM（AnyIO）
tick.py           TickSource — 本地定时 HH:MM 消息源
```

### BotInstance（Dingtalk SDK）

**需要 `pip install alibabacloud_dingtalk`。**未装时会返回 `_MissingSDK` 占位类，实例化时抛出 `ImportError`。

```python
from adapters.messaging import BotInstance

bot = BotInstance(
    name="order_bot",
    app_key="your_app_key",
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

## persistence/ — 爬虫 / 存储

```
crawlers.py   PlaywrightCrawler — 支持动态网页 + Stealth 模式
storage.py   JsonFileStorage — JSON 文件持久化
              MemoryCache — 进程内内存缓存
```

### PlaywrightCrawler

```python
from adapters.persistence import PlaywrightCrawler

crawler = PlaywrightCrawler(timeout=30000, headless=True, stealth=True)
html = await crawler.fetch("https://example.com")
elements = await crawler.parse(html, ".product-item")
screenshot = await crawler.screenshot("https://example.com")
```

### Storage

```python
from adapters.persistence import JsonFileStorage, MemoryCache

storage = JsonFileStorage("./data")
await storage.save("key", {"foo": "bar"})
data = await storage.load("key")

cache = MemoryCache()
await cache.set("key", "value")
val = await cache.get("key")
```

## workflows/ — Saga 持久化

```
protocol.py      SagaStore — Protocol（与平台无关）
memory_store.py  MemorySagaStore — 进程内 dict 实现（测试用）
sqlite_store.py SqliteSagaStore — SQLite 单进程生产实现
```

### SagaStore Protocol

```python
from adapters.workflows import SagaStore, MemorySagaStore, SqliteSagaStore

store: SagaStore = MemorySagaStore()  # 测试
store: SagaStore = SqliteSagaStore("saga.db")  # 生产
```
