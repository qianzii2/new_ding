# crawlers/base — 爬虫基础组件

> 设计参考：Crawlee Python 框架。提供 BaseCrawler 之下的所有横切能力。

## 文件职责

| 文件 | 说明 |
| --- | --- |
| `errors.py` | 异常体系（LoginError / SessionExpiredError / CaptchaError / RateLimitError / NetworkError / ParseError / ProxyError / BrowserError） |
| `config.py` | IdentityConfig / ProxyConfig / RetryConfig / RateLimitConfig / MetricsConfig |
| `registry.py` | CrawlerRegistry — 爬虫注册中心 |
| `metrics.py` | MetricsCollector — 指标收集 |
| `rate_limiter.py` | RateLimiter — 令牌桶限流 |
| `page_pool.py` | PagePool — Playwright Page 对象池 |
| `browser_instance.py` | BrowserInstance — 单身份浏览器实例 |
| `lifecycle.py` | LifecycleManager — 实例生命周期管理 |
| `crawler.py` | BaseCrawler — 爬虫基类 |
| `factory.py` | create_enhanced_crawler — 便捷工厂 |

## IdentityConfig

定义一个登录身份：

```python
from adapters.crawlers.base import IdentityConfig

IdentityConfig(
    name="调度",
    login_url="http://{{DISPATCH_HOST}}/cs/login.html",
    username_selector="#username",
    password_selector="#password",
    submit_selector="button[type=submit]",
    username="your_user",
    password="your_password",
)
```

## ProxyConfig

代理池，支持三种轮换策略：

```python
from adapters.crawlers.base import ProxyConfig

p = ProxyConfig(
    proxies=["http://proxy1:8080", "http://proxy2:8080"],
    rotate_on="per_identity",  # per_request | per_identity | per_minute
    max_failures=3,
)
```

## RetryConfig

```python
from adapters.crawlers.base import RetryConfig

r = RetryConfig(
    max_retries=3,
    base_delay=1.0,
    max_delay=60.0,
    exponential_base=2.0,
    retry_on=(NetworkError, RateLimitError, ProxyError),
    jitter=True,
)
```

## MetricsCollector

```python
from adapters.crawlers.base import MetricsCollector, MetricsConfig

metrics = MetricsCollector(MetricsConfig(enabled=True, prefix="my_crawler"))
metrics.inc("requests_total", labels={"status": "200"})
metrics.observe("request_duration", 0.125)
print(metrics.to_prometheus())
```

## CrawlerRegistry

```python
from adapters.crawlers import BaseCrawler, CrawlerRegistry

@CrawlerRegistry.register(name="my_spider", display_name="我的爬虫", tags=["test"])
class MyCrawler(BaseCrawler):
    name = "my_spider"

# 列举
for meta in CrawlerRegistry.list_all():
    print(meta.name, meta.tags)

# 创建
inst = CrawlerRegistry.create("my_spider", identities=[...])
```

## LifecycleManager

```python
from adapters.crawlers.base import LifecycleManager

lm = LifecycleManager(idle_timeout=300, max_instances=20)
await lm.register("identity1", instance)
inst = await lm.get("identity1")
task = lm.start_periodic_cleanup(interval=60)
await lm.shutdown()
```

## PagePool

```python
from adapters.crawlers.base import PagePool

pool = PagePool(context, max_pages=5)
page = await pool.acquire()
try:
    await page.goto(url)
finally:
    await pool.release(page, reset_page=True)
```

## BrowserInstance

| 字段 | 含义 |
| --- | --- |
| `identity` | 身份标识 |
| `browser` / `context` / `page` | Playwright 资源 |
| `page_pool` | PagePool 实例 |
| `request_count` | 已处理请求数 |
