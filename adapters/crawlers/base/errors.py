# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""增强错误类.

细粒度异常分类, 便于错误处理和调试.
"""

from __future__ import annotations


class CrawlerError(Exception):
    """爬虫异常基类."""

    def __init__(
        self,
        message: str,
        *,
        identity: str | None = None,
        url: str | None = None,
    ):
        super().__init__(message)
        self.identity = identity
        self.url = url

    def __str__(self) -> str:
        parts = [super().__str__()]
        if self.identity:
            parts.append(f"identity={self.identity}")
        if self.url:
            parts.append(f"url={self.url}")
        return " | ".join(parts)


class LoginError(CrawlerError):
    """登录失败 (账号密码错误/页面结构变化/网络异常)."""


class SessionExpiredError(CrawlerError):
    """会话过期, 需要重新登录."""


class CaptchaError(CrawlerError):
    """验证码识别失败 (滑动/点选/文字)."""


class RateLimitError(CrawlerError):
    """触发目标网站速率限制."""

    def __init__(
        self,
        message: str,
        *,
        retry_after: int | None = None,
        identity: str | None = None,
        url: str | None = None,
    ):
        super().__init__(message, identity=identity, url=url)
        self.retry_after = retry_after


class NetworkError(CrawlerError):
    """网络异常 (超时/DNS/连接被拒绝/SSL错误)."""


class ParseError(CrawlerError):
    """HTML/XML 解析失败 (选择器错误/格式异常)."""


class ProxyError(CrawlerError):
    """代理连接失败或代理无效/被封禁."""


class BrowserError(CrawlerError):
    """浏览器实例异常 (崩溃/无响应/资源耗尽)."""


class ResourceExhaustedError(CrawlerError):
    """资源耗尽 (内存/文件描述符/Page 池满/并发超限)."""
