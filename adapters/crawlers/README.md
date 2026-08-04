# crawlers — 外部网页爬虫

> **设计参考**：Crawlee Python 框架。统一通过 `CrawlerRegistry` 注册与查找，业务爬虫只关心"登录后该做什么"，登录 / 限流 / 重试 / 指标等横切能力由 `BaseCrawler` 提供。

## 目录结构

```
crawlers/
├── __init__.py              统一出口：从 base + dispatch + reports 聚合
├── base/                    基础组件（详见 base/README.md）
│   ├── __init__.py
│   ├── errors.py            细粒度异常体系
│   ├── config.py            IdentityConfig / ProxyConfig / RetryConfig / RateLimitConfig / MetricsConfig
│   ├── registry.py          CrawlerMeta + CrawlerRegistry
│   ├── metrics.py           MetricsCollector
│   ├── rate_limiter.py      RateLimiter
│   ├── page_pool.py         PagePool (Playwright Page 复用)
│   ├── browser_instance.py  BrowserInstance (单身份 + 浏览器实例 + cookies)
│   ├── lifecycle.py         LifecycleManager (idle / max-pages 回收)
│   ├── crawler.py           BaseCrawler
│   └── factory.py           create_enhanced_crawler / create_simple_crawler
├── dispatch.py              DispatchCrawler (调度系统, 已注册)
└── reports.py               ReportDownloader  + ReportConfig (运营报表, 已注册)
```

## 快速上手

```python
from adapters.crawlers import (
    CrawlerRegistry,
    IdentityConfig,
    DispatchCrawler,
    ReportDownloader,
)

# 1. 列出所有已注册爬虫
for meta in CrawlerRegistry.list_all():
    print(f"{meta.name}: {meta.display_name}  tags={meta.tags}")

# 2. 按标签筛选
for meta in CrawlerRegistry.list_by_tag("erp"):
    print(meta.name)

# 3. 通过 Registry 创建实例
identities = [
    IdentityConfig(
        name="调度",
        login_url="http://{{DISPATCH_HOST}}/cs/login.html",
        username_selector="#username",
        password_selector="#password",
        submit_selector="button[type=submit]",
        username="your_user",
        password="your_password",  # pragma: allowlist secret
    ),
]
crawler = CrawlerRegistry.create("dispatch", identities=identities)

# 4. 直接引用具体类
crawler = DispatchCrawler(identities=identities)
```

## 注册自定义爬虫

```python
from adapters.crawlers import BaseCrawler, CrawlerRegistry, IdentityConfig


@CrawlerRegistry.register(
    name="my_spider",
    display_name="我的爬虫",
    description="示例：自动登录并抓取列表",
    tags=["test", "demo"],
)
class MyCrawler(BaseCrawler):
    name = "my_spider"

    async def _do_login(self, inst) -> None:
        # 自定义登录逻辑（默认实现走 IdentityConfig 字段）
        ...

    async def _do_crawl(self, inst) -> None:
        # 自定义抓取逻辑
        html = await inst.page.content()
        ...


# 通过 Registry 创建
crawler = CrawlerRegistry.create("my_spider", identities=[...])
```

## BaseCrawler 能力

`BaseCrawler` 提供开箱即用的横切能力：

| 能力 | 说明 |
| --- | --- |
| 多身份 (`IdentityConfig`) | 一个爬虫实例可承载多个登录身份（如不同账号） |
| 代理轮换 | `ProxyConfig` 支持 `per_request` / `per_identity` / `per_minute` 三种轮换策略 |
| 速率限制 | `RateLimitConfig`（基于令牌桶） |
| 重试 | `RetryConfig`（指数退避 + 抖动） |
| 浏览器 / Page 池 | `PagePool` + `BrowserInstance`；按 `max_pages_per_identity` 上限管理 |
| 生命周期 | `LifecycleManager` 自动回收 idle 浏览器实例 |
| 指标 | `MetricsCollector` 自动采集请求 / 失败 / 延迟 |
| 异常细分 | `LoginError` / `SessionExpiredError` / `CaptchaError` / `RateLimitError` / `NetworkError` / `ParseError` / `ProxyError` / `BrowserError` / `ResourceExhaustedError` |

### create_enhanced_crawler 便捷工厂

```python
from adapters.crawlers import IdentityConfig, create_enhanced_crawler

crawler = create_enhanced_crawler(
    identities=[IdentityConfig(name="default", login_url=...,
                               username="u", password="p")],  # pragma: allowlist secret
    name="my_crawler",
    enable_proxy=True,
    proxy_list=["http://proxy1:8080", "http://proxy2:8080"],
    enable_rate_limit=True,
    requests_per_minute=30,
    requests_per_second=1,
    burst_size=5,
    max_retries=3,
    base_delay=1.0,
    max_pages_per_identity=3,
    idle_timeout=300,
)
```

### create_simple_crawler 极简工厂

```python
from adapters.crawlers import create_simple_crawler

crawler = create_simple_crawler(
    login_url="https://example.com/login",
    username="user",
    password="pass",  # pragma: allowlist secret
    name="demo",
)
```

## DispatchCrawler（已注册）

调度系统内部运营平台的数据抓取。

```python
from adapters.crawlers import CrawlerRegistry, IdentityConfig

identities = [
    IdentityConfig(
        name="调度",
        login_url="http://{{DISPATCH_HOST}}/cs/login.html",
        username="your_user",
        password="your_password",  # pragma: allowlist secret
    ),
]
crawler = CrawlerRegistry.create("dispatch", identities=identities)

# 1. 登录并提取 DispatchSession
session = await crawler.ensure_dispatch_session()

# 2. 同步 API（在 async 上下文外可用）
df = crawler.fetch_queue_status(["2410161517348874", "..."])
df = crawler.fetch_daily_touch(start_time=..., end_time=..., rows=200)
df = crawler.fetch_touch_records(start_time=..., end_time=..., pattern="...", page=1, rows=200)
skill_ids = crawler.fetch_login_skill_ids()

# 3. async 变体（用于已在 async 上下文中的 handler）
df = await crawler._fetch_queue_status_async(session, skill_group_ids)
```

返回结果统一为 `polars.DataFrame`，可继续走 `SnapshotStore` 落盘。

模块内还提供同名无状态函数（`fetch_queue_status` / `fetch_daily_touch` / `fetch_touch_records` / `fetch_login_skill_ids`），便于在测试或单次调用场景下不构造 `DispatchCrawler` 实例。

## ReportDownloader（已注册）

运营平台自助服务系统的报表下载器。

```python
from adapters.crawlers import ReportConfig, ReportDownloader
from adapters.crawlers import IdentityConfig

crawler = ReportDownloader(
    identities=[
        IdentityConfig(
            name="platform",
            login_url="http://{{REPORTS_HOST}}:{{REPORTS_PORT}}/cem/custom/system/user/login",
            username="your_user",
            password="your_password",  # pragma: allowlist secret
        ),
    ],
)

# 1. 下载单张报表
local_path = await crawler.download(
    report_key="03客服代表工作量",
    days_ago=1,
    config=ReportConfig(
        display_name="03客服代表工作量",
        download_dir="./downloads",
        file_glob="*.xlsx",
    ),
)

# 2. 批量下载
report_keys = ["03客服代表工作量", "满意度统计表", "自闭环工单"]
paths = await crawler.download_many(report_keys, days_ago=1)
```

特性：

- 自助服务平台的 **用户名 + 密码 + 验证码 OCR** 登录（`ddddocr` 可选依赖）
- 报表 → 配置 → 文件 完美对应（按 `display_name` 匹配下载文件）
- 自动处理日期范围选择、触发导出、读取下载目录

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 添加新的爬虫类型 | `@CrawlerRegistry.register` + 继承 `BaseCrawler` |
| 调整代理 / 限流 / 重试 / 指标 | 构造时传入 `ProxyConfig` / `RateLimitConfig` / `RetryConfig` / `MetricsConfig` |
| 细粒度异常捕获 | `crawlers/base/errors.py`（`LoginError` / `SessionExpiredError` / ...） |
| 自定义 Browse 池管理 | `crawlers/base/page_pool.py` + `crawlers/base/lifecycle.py` |
| 自定义指标推送 | `crawlers/base/metrics.py` |
