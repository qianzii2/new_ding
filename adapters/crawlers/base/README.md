# crawlers/base — 爬虫基础组件

> **设计参考**：Crawlee Python 框架。提供 `BaseCrawler` 之下的所有横切能力：登录身份、代理、限流、重试、指标、Page 池、生命周期、注册中心。

## 文件职责

| 文件 | 职责 | 关键导出 |
| --- | --- | --- |
| `errors.py` | 细粒度异常体系，附带 `identity` / `url` / `retry_after` 上下文 | `CrawlerError`, `LoginError`, `SessionExpiredError`, `CaptchaError`, `RateLimitError`, `NetworkError`, `ParseError`, `ProxyError`, `BrowserError`, `ResourceExhaustedError` |
| `config.py` | 各种 dataclass 配置 | `IdentityConfig`, `ProxyConfig`, `RetryConfig`, `RateLimitConfig`, `MetricsConfig` |
| `registry.py` | 爬虫注册中心（类变量字典 + ClassVar） | `CrawlerMeta`, `CrawlerRegistry` |
| `metrics.py` | 轻量级指标收集（Counter / Histogram / Gauge） | `MetricsCollector` |
| `rate_limiter.py` | 令牌桶限流器（按 identity 隔离） | `RateLimiter` |
| `page_pool.py` | Playwright `Page` 对象池 | `PagePool` |
| `browser_instance.py` | 单身份浏览器实例 + 资源的封装 | `BrowserInstance` |
| `lifecycle.py` | 实例注册 + 空闲清理 + 最大实例驱逐 | `LifecycleManager` |
| `crawler.py` | 爬虫基类（组合上面所有能力） | `BaseCrawler` |
| `factory.py` | 便捷工厂（一键生成增强版爬虫） | `create_enhanced_crawler`, `create_simple_crawler` |

## IdentityConfig

定义"一个登录身份"。

```python
from adapters.crawlers.base import IdentityConfig

IdentityConfig(
    name="调度",
    login_url="http://{{DISPATCH_HOST}}/cs/login.html",
    username_selector="#username",
    password_selector="#password",
    submit_selector="button[type=submit]",
    username="your_user",
    password="your_password",  # pragma: allowlist secret
    cookies_path="./.cookies/default.json",
    post_login_check_selector=".user-info",
    proxy="http://user:pass@proxy:8080",  # pragma: allowlist secret
)
```

`name` 在 `BaseCrawler` 内部作为唯一键使用：`request_count` / 限流桶 / Page 池 / Browser 生命周期都以它为粒度。

## ProxyConfig

代理池，支持三种轮换策略。

```python
from adapters.crawlers.base import ProxyConfig

p = ProxyConfig(
    proxies=[
        "http://proxy1:8080",
        "http://proxy2:8080",
        "http://proxy3:8080",
    ],
    rotate_on="per_identity",  # "per_request" | "per_identity" | "per_minute"
    max_failures=3,
)

# 取下一个可用代理
proxy = p.get_proxy(identity="user_a")

# 失败时标记
should_switch = p.mark_failure(proxy)

# 成功时重置
p.mark_success(proxy)
```

## RetryConfig

```python
from adapters.crawlers.base import RetryConfig

r = RetryConfig(
    max_retries=3,
    base_delay=1.0,
    max_delay=60.0,
    exponential_base=2.0,
    retry_on=(NetworkError, RateLimitError, ProxyError, TimeoutError, SessionExpiredError),
    jitter=True,
)

# 计算第 N 次重试的延迟
delay = r.get_delay(attempt=2)  # 例如 1.0 * 2**2 = 4.0, 加 ±25% 抖动
```

## RateLimitConfig + RateLimiter

```python
from adapters.crawlers.base import RateLimitConfig, RateLimiter

limiter = RateLimiter(
    RateLimitConfig(
        requests_per_minute=60,
        requests_per_second=2,
        burst_size=5,
    )
)

# 在请求前调用
wait = await limiter.acquire(identity="user_a")
if wait > 0:
    await asyncio.sleep(wait)
# ...执行请求
```

`try_acquire` / `get_available_tokens` 用于非阻塞场景。

## MetricsCollector

```python
from adapters.crawlers.base import MetricsCollector, MetricsConfig

metrics = MetricsCollector(MetricsConfig(enabled=True, prefix="my_crawler"))

metrics.inc("requests_total", labels={"status": "200"})
metrics.observe("request_duration", 0.125)
metrics.set_gauge("active_workers", 5)

# 摘要
print(metrics.get_summary())

# Prometheus 导出
print(metrics.to_prometheus())

metrics.reset()
```

## CrawlerRegistry

参考 Crawlee 框架，所有具体爬虫在模块导入时通过装饰器注册。

```python
from adapters.crawlers import BaseCrawler, CrawlerRegistry


@CrawlerRegistry.register(
    name="my_spider",
    display_name="我的爬虫",
    description="示例",
    tags=["test", "demo"],
)
class MyCrawler(BaseCrawler):
    name = "my_spider"
    ...

# 列举
for meta in CrawlerRegistry.list_all():
    print(meta.name, meta.tags)

# 标签筛选
for meta in CrawlerRegistry.list_by_tag("erp"):
    print(meta.name)

# 创建
inst = CrawlerRegistry.create("my_spider", identities=[...])

# 查具体类
cls = CrawlerRegistry.get("my_spider")

# 反注册（主要用于测试）
CrawlerRegistry.unregister("my_spider")
```

## BaseCrawler

整合所有横切能力的基类，业务爬虫只需要继承并实现 `_do_login` / `_do_crawl` 等钩子。

```python
from adapters.crawlers import BaseCrawler, IdentityConfig


class MyCrawler(BaseCrawler):
    name = "my_spider"

    async def _do_login(self, inst) -> None:
        # 默认实现走 IdentityConfig 的 selector 直接填充点击
        # 自定义时可 override
        ...

    async def _do_crawl(self, inst) -> None:
        # 业务抓取逻辑
        await inst.page.goto("https://example.com")
        ...
```

主要 API：

| 方法 | 说明 |
| --- | --- |
| `ensure_session(identity)` | 取出或创建指定身份的 `BrowserInstance`（懒加载） |
| `crawl(identity)` | 完整流程：登录 → 抓取 → 关闭 |
| `close_all()` | 关闭所有实例 |

## LifecycleManager

集中管理 `BrowserInstance` 生命周期。

```python
from adapters.crawlers.base import LifecycleManager

lm = LifecycleManager(idle_timeout=300, max_instances=20)

# 注册与查询
await lm.register("identity1", instance)
inst = await lm.get("identity1")

# 手动清理
removed = await lm.remove("identity1")

# 启动空闲清理
task = lm.start_periodic_cleanup(interval=60)

# 关闭所有
await lm.shutdown()

# 统计
print(lm.get_all_stats())
```

`max_instances` 触发后会自动按 `last_used` 驱逐最久未使用的实例；`add_evict_callback` 可让外部同步清理引用。

## PagePool

每个 `BrowserInstance` 持有一个 `PagePool`，按 `max_pages` 上限自动分配 / 释放 `Page`。

```python
pool = PagePool(context, max_pages=5)

page = await pool.acquire()
try:
    await page.goto(url)
finally:
    await pool.release(page, reset_page=True)  # 跳 about:blank 隔离上一个请求状态

# 批量
pages = await pool.acquire_many(count=3)

# 关闭
await pool.close_all()
```

`reset_page=True` 时释放时会跳转 `about:blank`，避免下一个使用者看到上一个请求的 DOM / cookies / 导航历史。

## BrowserInstance

封装"一个身份 = 一个 Chromium"。

| 字段 | 含义 |
| --- | --- |
| `identity` | 身份标识 |
| `browser` / `context` / `page` | Playwright 资源 |
| `page_pool` | `PagePool` 实例 |
| `last_used` / `created_at` | 时间戳（`time.monotonic()`） |
| `request_count` | 已处理请求数 |

`touch()` 刷新 `last_used`；`get_stats()` 返回 dict 形式摘要；`idle_seconds` / `age_seconds` 便于外部判定清理。

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 注册中心查找特定爬虫 | `CrawlerRegistry.list_by_tag` / `CrawlerRegistry.get` |
| 新增配置字段 | `crawlers/base/config.py` |
| 自定义指标维度 | `MetricsCollector` 的 `labels` 参数 |
| 自定义 Page 池策略 | 继承 `PagePool` |
| 跨实例通知 / 资源回收 | `LifecycleManager.add_evict_callback` |
