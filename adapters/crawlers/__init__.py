# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Crawlers - 外部网页抓取适配器.

设计参考 Crawlee Python 框架理念:
- CrawlerRegistry: 爬虫注册中心,统一管理所有爬虫
- BaseCrawler: 爬虫基类,统一定义接口

使用 @CrawlerRegistry.register 注册爬虫::

    from adapters.crawlers.base import CrawlerRegistry


    @CrawlerRegistry.register(name="my_crawler", display_name="我的爬虫")
    class MyCrawler(BaseCrawler): ...
"""

from adapters.crawlers.base import (
    BaseCrawler,
    BrowserInstance,
    CaptchaError,
    CrawlerError,
    CrawlerMeta,
    CrawlerRegistry,
    IdentityConfig,
    LifecycleManager,
    MetricsCollector,
    MetricsConfig,
    NetworkError,
    PagePool,
    ProxyConfig,
    RateLimiter,
    RateLimitConfig,
    RateLimitError,
    RetryConfig,
    create_enhanced_crawler,
)
from adapters.crawlers.dispatch import (
    DispatchCrawler,
    DispatchSession,
    fetch_daily_touch,
    fetch_login_skill_ids,
    fetch_queue_status,
    fetch_touch_records,
)
from adapters.crawlers.reports import ReportConfig, ReportDownloader

__all__ = [
    # 基础组件
    "BaseCrawler",
    "BrowserInstance",
    "CrawlerMeta",
    "CrawlerRegistry",
    "IdentityConfig",
    "PagePool",
    "RateLimiter",
    "MetricsCollector",
    "LifecycleManager",
    # 配置类
    "ProxyConfig",
    "RetryConfig",
    "RateLimitConfig",
    "MetricsConfig",
    # 错误类
    "CrawlerError",
    "CaptchaError",
    "NetworkError",
    "RateLimitError",
    # 便捷函数
    "create_enhanced_crawler",
    # 爬虫实现
    "DispatchCrawler",
    "DispatchSession",
    "ReportConfig",
    "ReportDownloader",
    # 工具函数
    "fetch_daily_touch",
    "fetch_login_skill_ids",
    "fetch_queue_status",
    "fetch_touch_records",
]
