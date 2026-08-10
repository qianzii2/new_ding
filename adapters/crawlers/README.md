# crawlers — 外部网页爬虫

> 设计参考：Crawlee Python 框架。统一通过 `CrawlerRegistry` 注册与查找。

## 目录结构

```
crawlers/
├── base/                # 基础组件
│   ├── errors.py       # 异常体系
│   ├── config.py       # IdentityConfig / ProxyConfig / RetryConfig / RateLimitConfig
│   ├── registry.py     # CrawlerRegistry
│   ├── metrics.py      # MetricsCollector
│   ├── rate_limiter.py # RateLimiter
│   ├── page_pool.py    # PagePool
│   ├── browser_instance.py # BrowserInstance
│   ├── lifecycle.py    # LifecycleManager
│   └── crawler.py      # BaseCrawler
├── dispatch.py         # DispatchCrawler（调度系统）
└── reports.py          # ReportDownloader（运营报表）
```

## 快速上手

```python
from adapters.crawlers import CrawlerRegistry, DispatchCrawler, ReportDownloader

# 列出所有爬虫
for meta in CrawlerRegistry.list_all():
    print(f"{meta.name}: {meta.display_name}")

# 创建实例
crawler = CrawlerRegistry.create("dispatch", identities=[...])
```

## 注册自定义爬虫

```python
from adapters.crawlers import BaseCrawler, CrawlerRegistry

@CrawlerRegistry.register(
    name="my_spider",
    display_name="我的爬虫",
    description="示例",
    tags=["test"],
)
class MyCrawler(BaseCrawler):
    name = "my_spider"

    async def _do_login(self, inst) -> None:
        ...

    async def _do_crawl(self, inst) -> None:
        html = await inst.page.content()
        ...

crawler = CrawlerRegistry.create("my_spider", identities=[...])
```

## BaseCrawler 能力

| 能力 | 说明 |
| --- | --- |
| 多身份 | 一个爬虫实例可承载多个登录身份 |
| 代理轮换 | per_request / per_identity / per_minute 三种策略 |
| 速率限制 | 令牌桶限流 |
| 重试 | 指数退避 + 抖动 |
| 浏览器池 | PagePool + BrowserInstance |
| 指标 | MetricsCollector 自动采集 |

## DispatchCrawler

```python
from adapters.crawlers import DispatchCrawler, IdentityConfig

crawler = DispatchCrawler(identities=[
    IdentityConfig(name="调度", login_url="http://...", username="u", password="p"),
])

session = await crawler.ensure_dispatch_session()
df = crawler.fetch_queue_status(["2410161517348874", "..."])
df = crawler.fetch_daily_touch(start_time=..., end_time=..., rows=200)
skill_ids = crawler.fetch_login_skill_ids()
```

## ReportDownloader

```python
from adapters.crawlers import ReportDownloader, IdentityConfig, ReportConfig

crawler = ReportDownloader(identities=[
    IdentityConfig(name="platform", login_url="http://...", username="u", password="p"),
])

local_path = await crawler.download(
    report_key="03客服代表工作量",
    days_ago=1,
    config=ReportConfig(display_name="03客服代表工作量", download_dir="./downloads"),
)
```

详见 [`base/README.md`](base/README.md)
