# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""便捷工厂函数.

提供快速创建增强版爬虫的入口.
"""

from __future__ import annotations

from typing import Any

from adapters.crawlers.base.config import (
    MetricsConfig,
    ProxyConfig,
    RateLimitConfig,
    RetryConfig,
)
from adapters.crawlers.base.crawler import BaseCrawler


# =============================================================================
# 工厂函数
# =============================================================================


def create_enhanced_crawler(
    *args: Any,
    enable_proxy: bool = False,
    proxy_list: list[str] | None = None,
    enable_metrics: bool = True,
    enable_rate_limit: bool = True,
    requests_per_minute: int = 60,
    requests_per_second: int = 2,
    burst_size: int = 5,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_pages_per_identity: int = 3,
    idle_timeout: float = 300,
    name: str = "",
    **kwargs: Any,
) -> BaseCrawler:
    """创建增强版爬虫的便捷工厂函数.

    Args:
        *args: 传递给爬虫的位置参数
        enable_proxy: 是否启用代理轮询
        proxy_list: 代理列表
        enable_metrics: 是否启用监控
        enable_rate_limit: 是否启用速率限制
        requests_per_minute: 每分钟请求数限制
        requests_per_second: 每秒请求数限制
        burst_size: 突发容量
        max_retries: 最大重试次数
        base_delay: 重试基础延迟
        max_pages_per_identity: 每个 identity 的最大 Page 数
        idle_timeout: 空闲实例超时秒数
        name: 爬虫名称, 用于指标和日志标识
        **kwargs: 传递给爬虫的关键字参数

    Returns:
        配置好的爬虫实例

    用法::

        crawler = create_enhanced_crawler(
            identities=[...],
            name="my_crawler",
            enable_proxy=True,
            proxy_list=["http://proxy1:8080"],
            enable_rate_limit=True,
            requests_per_minute=30,
        )
    """
    # 代理配置
    proxy_config: ProxyConfig | None = None
    if enable_proxy and proxy_list:
        proxy_config = ProxyConfig(proxies=proxy_list)

    # 速率限制配置
    rate_limit_config: RateLimitConfig | None = None
    if enable_rate_limit:
        rate_limit_config = RateLimitConfig(
            requests_per_minute=requests_per_minute,
            requests_per_second=requests_per_second,
            burst_size=burst_size,
        )

    # 重试配置
    retry_config = RetryConfig(
        max_retries=max_retries,
        base_delay=base_delay,
    )

    # 监控配置
    metrics_config: MetricsConfig | None = None
    if enable_metrics:
        metrics_config = MetricsConfig(enabled=True)

    return BaseCrawler(
        *args,
        name=name,
        proxy_config=proxy_config,
        retry_config=retry_config,
        rate_limit_config=rate_limit_config,
        metrics_config=metrics_config,
        max_pages_per_identity=max_pages_per_identity,
        idle_timeout=idle_timeout,
        **kwargs,
    )


def create_simple_crawler(
    login_url: str,
    username: str,
    password: str,
    username_selector: str = "#username",
    password_selector: str = "#password",
    submit_selector: str = "button[type=submit]",
    *,
    name: str = "simple",
    timeout: int = 30000,
    headless: bool = True,
    enable_rate_limit: bool = True,
    requests_per_minute: int = 60,
) -> BaseCrawler:
    """创建简单爬虫的便捷工厂函数.

    Args:
        login_url: 登录页面 URL
        username: 登录用户名
        password: 登录密码
        username_selector: 用户名输入框选择器
        password_selector: 密码输入框选择器
        submit_selector: 提交按钮选择器
        name: 爬虫名称
        timeout: 超时毫秒数
        headless: 是否无头模式
        enable_rate_limit: 是否启用速率限制
        requests_per_minute: 每分钟请求数

    Returns:
        配置好的爬虫实例
    """
    from adapters.crawlers.base.config import IdentityConfig

    identity = IdentityConfig(
        name="default",
        login_url=login_url,
        username_selector=username_selector,
        password_selector=password_selector,
        submit_selector=submit_selector,
        username=username,
        password=password,
    )

    rate_limit_config: RateLimitConfig | None = None
    if enable_rate_limit:
        rate_limit_config = RateLimitConfig(requests_per_minute=requests_per_minute)

    return BaseCrawler(
        identities=[identity],
        timeout=timeout,
        headless=headless,
        rate_limit_config=rate_limit_config,
    )
