# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Page 对象池.

支持多并发 page 管理.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from adapters.crawlers.base.errors import ResourceExhaustedError

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext


# =============================================================================
# Page 池
# =============================================================================


class PagePool:
    """Page 对象池.

    自动管理多个 Page 实例, 支持并发获取/释放.

    用法::

        pool = PagePool(context, max_pages=5)

        # 获取可用 page
        page = await pool.acquire()

        # ... 使用 page ...

        # 释放回池
        await pool.release(page)

        # 关闭所有 page
        await pool.close_all()
    """

    def __init__(self, context: "BrowserContext", max_pages: int = 5):
        """初始化 Page 池.

        Args:
            context: Playwright BrowserContext
            max_pages: 最大 Page 数量
        """
        self.context = context
        self.max_pages = max_pages
        self._pages: list[Any] = []
        self._busy: set[int] = set()
        self._lock = asyncio.Lock()

    async def acquire(self) -> Any:
        """获取可用 Page.

        自动分配空闲 Page 或创建新的 Page (如果未达上限).

        Returns:
            可用的 Page 实例

        Raises:
            ResourceExhaustedError: Page 池已满时抛出
        """
        async with self._lock:
            available = [i for i in range(len(self._pages)) if i not in self._busy]

            if available:
                idx = available[0]
            elif len(self._pages) < self.max_pages:
                page = await self.context.new_page()
                idx = len(self._pages)
                self._pages.append(page)
            else:
                raise ResourceExhaustedError(
                    f"Page 池已满 ({self.max_pages}), "
                    f"当前活跃: {len(self._busy)}, 等待释放"
                )

            self._busy.add(idx)
            return self._pages[idx]

    async def acquire_many(self, count: int) -> list[Any]:
        """批量获取多个 Page.

        Args:
            count: 需要获取的数量

        Returns:
            Page 实例列表

        Raises:
            ResourceExhaustedError: 资源不足时抛出
        """
        pages = []
        for _ in range(count):
            pages.append(await self.acquire())
        return pages

    async def release(self, page: Any, *, reset_page: bool = False) -> None:
        """释放 Page 回池.

        Args:
            page: 要释放的 Page 实例
            reset_page: 是否在归还前重置页面状态 (跳转到 about:blank),
                避免下一个使用者看到上一个请求的 DOM/cookies/导航历史
        """
        async with self._lock:
            for i, p in enumerate(self._pages):
                if p is page:
                    if reset_page:
                        try:
                            await page.goto("about:blank")
                        except Exception:
                            pass
                    self._busy.discard(i)
                    break

    async def release_all(self) -> None:
        """释放所有 Page 回池."""
        async with self._lock:
            self._busy.clear()

    async def close_all(self) -> None:
        """关闭所有 Page 并清空池."""
        async with self._lock:
            for page in self._pages:
                try:
                    await page.close()
                except Exception:
                    pass
            self._pages.clear()
            self._busy.clear()

    async def close_busy(self) -> int:
        """关闭所有忙碌的 Page, 返回关闭数量."""
        async with self._lock:
            busy_indices = list(self._busy)
            self._busy.clear()
            closed_count = 0
            for idx in sorted(busy_indices, reverse=True):
                try:
                    await self._pages[idx].close()
                    closed_count += 1
                except Exception:
                    pass
                del self._pages[idx]
            return closed_count

    @property
    def total_count(self) -> int:
        """池中 Page 总数."""
        return len(self._pages)

    @property
    def active_count(self) -> int:
        """当前活跃 (忙碌) 的 Page 数."""
        return len(self._busy)

    @property
    def available_count(self) -> int:
        """当前可用的 Page 数."""
        return len(self._pages) - len(self._busy)

    def is_full(self) -> bool:
        """池是否已满."""
        return len(self._pages) >= self.max_pages
