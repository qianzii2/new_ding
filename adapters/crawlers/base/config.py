# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""配置类.

定义爬虫运行所需的各种配置.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Literal

from adapters.crawlers.base.errors import NetworkError, ProxyError, RateLimitError, SessionExpiredError


# =============================================================================
# 身份配置
# =============================================================================


@dataclass
class IdentityConfig:
    """单身份配置.

    Attributes:
        name: 身份标识名称
        login_url: 登录页面 URL
        username_selector: 用户名输入框 CSS 选择器
        password_selector: 密码输入框 CSS 选择器
        submit_selector: 提交按钮 CSS 选择器
        username: 登录用户名
        password: 登录密码
        cookies_path: Cookies 缓存文件路径
        post_login_check_selector: 登录成功检查选择器
        proxy: 身份专属代理地址
    """

    name: str
    login_url: str
    username_selector: str = ""
    password_selector: str = ""
    submit_selector: str = ""
    username: str = ""
    password: str = ""
    cookies_path: str | None = None
    post_login_check_selector: str | None = None
    proxy: str | None = None


# =============================================================================
# 代理配置
# =============================================================================


@dataclass
class ProxyConfig:
    """代理池配置.

    支持按请求/身份轮换代理, 自动失败切换.

    Attributes:
        proxies: 代理列表
        rotate_on: 轮换策略 (per_request | per_identity | per_minute)
        max_failures: 连续失败后切换代理的阈值
    """

    proxies: list[str] = field(default_factory=list)
    rotate_on: Literal["per_request", "per_identity", "per_minute"] = "per_request"
    max_failures: int = 3
    _failure_count: dict[str, int] = field(default_factory=dict, repr=False)
    _current_index: dict[str, int] = field(default_factory=dict, repr=False)

    def get_proxy(self, identity: str | None = None) -> str | None:
        """获取下一个可用代理.

        Args:
            identity: 身份标识, 用于按身份轮换

        Returns:
            代理地址, 无可用代理返回 None
        """
        if not self.proxies:
            return None

        if self.max_failures <= 0:
            msg = f"max_failures 必须 > 0, 实际为 {self.max_failures!r}"
            raise ValueError(msg)

        valid_strategies = {"per_request", "per_identity", "per_minute"}
        if self.rotate_on not in valid_strategies:
            msg = f"rotate_on 必须是 {valid_strategies} 之一, 实际为 {self.rotate_on!r}"
            raise ValueError(msg)

        key = identity or "_global"
        if key not in self._current_index:
            self._current_index[key] = 0

        working = self.get_working_proxies()
        if not working:
            return None

        if self.rotate_on == "per_request":
            n = len(self.proxies)
            attempts = 0
            start_idx = self._current_index[key] % n
            idx = start_idx
            while attempts < n:
                proxy = self.proxies[idx]
                if self._failure_count.get(proxy, 0) < self.max_failures:
                    self._current_index[key] = (idx + 1) % n
                    return proxy
                idx = (idx + 1) % n
                attempts += 1
            return None

        # per_identity / per_minute: 返回当前有效的第一个代理
        working_0 = working[0]
        for i, p in enumerate(self.proxies):
            if p == working_0:
                self._current_index[key] = i
                break
        return working_0

    def mark_failure(self, proxy: str) -> bool:
        """标记代理失败, 返回是否应切换代理.

        Args:
            proxy: 失败的代理地址

        Returns:
            True 如果失败次数超过阈值
        """
        self._failure_count[proxy] = self._failure_count.get(proxy, 0) + 1
        return self._failure_count[proxy] >= self.max_failures

    def mark_success(self, proxy: str) -> None:
        """标记代理成功, 重置失败计数.

        Args:
            proxy: 成功的代理地址
        """
        self._failure_count.pop(proxy, None)

    def get_working_proxies(self) -> list[str]:
        """获取当前可用的代理列表."""
        return [p for p in self.proxies if self._failure_count.get(p, 0) < self.max_failures]


# =============================================================================
# 重试配置
# =============================================================================


@dataclass
class RetryConfig:
    """重试策略配置.

    Attributes:
        max_retries: 最大重试次数
        base_delay: 基础延迟秒数
        max_delay: 最大延迟秒数
        exponential_base: 指数退避基数
        jitter: 是否添加随机抖动
    """

    max_retries: int = 3
    base_delay: float = 1.0
    max_delay: float = 60.0
    exponential_base: float = 2.0
    retry_on: tuple[type[Exception], ...] = (
        NetworkError,
        RateLimitError,
        ProxyError,
        TimeoutError,
        SessionExpiredError,
    )
    jitter: bool = True

    def get_delay(self, attempt: int) -> float:
        """计算重试延迟.

        Args:
            attempt: 当前重试次数 (从 0 开始)

        Returns:
            延迟秒数
        """
        delay = min(self.base_delay * (self.exponential_base**attempt), self.max_delay)

        if self.jitter:
            delay *= 0.75 + random.random() * 0.5  # [0.75x, 1.25x)

        return delay


# =============================================================================
# 速率限制配置
# =============================================================================


@dataclass
class RateLimitConfig:
    """速率限制配置.

    基于令牌桶算法.

    Attributes:
        requests_per_minute: 每分钟最大请求数
        requests_per_second: 每秒最大请求数
        burst_size: 允许的突发请求数
    """

    requests_per_minute: int = 60
    requests_per_second: int = 2
    burst_size: int = 5


# =============================================================================
# 监控配置
# =============================================================================


@dataclass
class MetricsConfig:
    """监控指标配置.

    Attributes:
        enabled: 是否启用指标收集
        prefix: 指标名称前缀
    """

    enabled: bool = True
    prefix: str = "crawler"
