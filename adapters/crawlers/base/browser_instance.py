# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""浏览器实例.

封装单个 Chromium 实例及相关资源.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from playwright.async_api import Browser, BrowserContext, Page

    from adapters.crawlers.base.page_pool import PagePool


# =============================================================================
# 浏览器实例
# =============================================================================


@dataclass
class BrowserInstance:
    """单进程 Chromium 实例.

    封装浏览器、上下文、Page 池等资源.

    Attributes:
        identity: 身份标识
        proxy: 当前使用的代理地址
        browser: Playwright Browser 实例
        context: Playwright BrowserContext 实例
        page: 默认 Page 实例
        page_pool: Page 对象池
        last_used: 最后使用时间戳
        created_at: 创建时间戳
        request_count: 已处理的请求数
    """

    identity: str
    proxy: str | None = None
    browser: Any = field(default=None, init=False)
    context: Any = field(default=None, init=False)
    page: Any = field(default=None, init=False)
    page_pool: Any = field(default=None, init=False)
    last_used: float = field(default_factory=time.monotonic, init=False)
    created_at: float = field(default_factory=time.monotonic, init=False)
    request_count: int = field(default=0, init=False)

    def touch(self) -> None:
        """更新最后使用时间."""
        self.last_used = time.monotonic()

    def increment_requests(self) -> int:
        """递增请求计数, 返回当前值."""
        self.request_count += 1
        return self.request_count

    @property
    def idle_seconds(self) -> float:
        """空闲秒数."""
        return time.monotonic() - self.last_used

    @property
    def age_seconds(self) -> float:
        """实例存活时长."""
        return time.monotonic() - self.created_at

    @property
    def is_alive(self) -> bool:
        """检查浏览器实例是否存活."""
        return self.browser is not None

    def get_stats(self) -> dict[str, Any]:
        """获取实例统计信息."""
        return {
            "identity": self.identity,
            "proxy": self.proxy,
            "request_count": self.request_count,
            "last_used": self.last_used,
            "created_at": self.created_at,
            "idle_seconds": self.idle_seconds,
            "age_seconds": self.age_seconds,
            "has_page_pool": self.page_pool is not None,
        }

    def __repr__(self) -> str:
        return (
            f"BrowserInstance("
            f"identity={self.identity!r}, "
            f"requests={self.request_count}, "
            f"idle={self.idle_seconds:.1f}s"
            f")"
        )
