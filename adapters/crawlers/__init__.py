# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Crawlers — 外部网页抓取适配器.

设计参考 Crawlee Python 框架理念:
- CrawlerRegistry: 爬虫注册中心，统一管理所有爬虫
- BaseCrawler: 爬虫基类，统一定义接口

使用 @CrawlerRegistry.register 注册爬虫::

    from adapters.crawlers import CrawlerRegistry

    @CrawlerRegistry.register(name="my_crawler", display_name="我的爬虫")
    class MyCrawler(BaseCrawler):
        ...
"""

from adapters.crawlers.base import (
    BaseCrawler,
    CrawlerMeta,
    CrawlerRegistry,
    IdentityConfig,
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
    # Registry
    "CrawlerMeta",
    "CrawlerRegistry",
    # Base
    "BaseCrawler",
    "IdentityConfig",
    # Dispatch
    "DispatchCrawler",
    "DispatchSession",
    "fetch_daily_touch",
    "fetch_login_skill_ids",
    "fetch_queue_status",
    "fetch_touch_records",
    # Reports
    "ReportConfig",
    "ReportDownloader",
]
