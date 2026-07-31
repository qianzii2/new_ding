# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Crawlers — 外部网页抓取适配器.

模块化设计:
- errors: 增强错误类
- config: 配置类
- registry: 爬虫注册中心
- metrics: 监控指标收集器
- rate_limiter: 速率限制器
- page_pool: Page 对象池
- browser_instance: 浏览器实例
- lifecycle: 生命周期管理器
- crawler: 基础爬虫类
- factory: 便捷工厂函数

设计参考 Crawlee Python 框架理念.
"""

from adapters.crawlers.base.errors import (
    BrowserError,
    CaptchaError,
    CrawlerError,
    LoginError,
    NetworkError,
    ParseError,
    ProxyError,
    RateLimitError,
    ResourceExhaustedError,
    SessionExpiredError,
)
from adapters.crawlers.base.config import (
    IdentityConfig,
    MetricsConfig,
    ProxyConfig,
    RateLimitConfig,
    RetryConfig,
)
from adapters.crawlers.base.registry import CrawlerMeta, CrawlerRegistry
from adapters.crawlers.base.metrics import MetricsCollector
from adapters.crawlers.base.rate_limiter import RateLimiter
from adapters.crawlers.base.page_pool import PagePool
from adapters.crawlers.base.browser_instance import BrowserInstance
from adapters.crawlers.base.lifecycle import LifecycleManager
from adapters.crawlers.base.crawler import BaseCrawler
from adapters.crawlers.base.factory import create_enhanced_crawler

__all__ = [
    # 错误类
    "CrawlerError",
    "LoginError",
    "SessionExpiredError",
    "CaptchaError",
    "RateLimitError",
    "NetworkError",
    "ParseError",
    "ProxyError",
    "BrowserError",
    "ResourceExhaustedError",
    # 配置类
    "IdentityConfig",
    "ProxyConfig",
    "RetryConfig",
    "RateLimitConfig",
    "MetricsConfig",
    # 注册中心
    "CrawlerMeta",
    "CrawlerRegistry",
    # 组件
    "MetricsCollector",
    "RateLimiter",
    "PagePool",
    "BrowserInstance",
    "LifecycleManager",
    # 爬虫
    "BaseCrawler",
    "create_enhanced_crawler",
]
