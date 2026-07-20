# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Playwright 爬虫实现 (生产用)。."""

from __future__ import annotations

from typing import Any, NoReturn, override

import aiohttp

from corepkg.runtime.ports import CrawlerClient

try:
    import playwright.async_api as playwright_async_api
except ImportError:
    playwright_async_api = None

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None


class _HttpCrawler(CrawlerClient):
    """基于 aiohttp 的简单 HTTP 爬虫。."""

    def __init__(self, timeout: int = 30, max_retries: int = 3) -> None:
        self.timeout = timeout
        self.max_retries = max_retries

    @override
    async def fetch(self, url: str) -> str:
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        async with aiohttp.ClientSession() as session, session.get(url, timeout=timeout) as resp:
            return await resp.text()

    @override
    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        if BeautifulSoup is None:
            msg = "HttpCrawler 需要安装 beautifulsoup4"
            raise RuntimeError(msg)
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, Any]] = [
            {
                "text": elem.get_text(),
                "html": str(elem),
                "tag": elem.name,
            }
            for elem in soup.select(selector)
        ]
        return results

    @override
    async def screenshot(self, url: str) -> NoReturn:
        """截取页面截图.

        Args:
            url: 页面 URL.

        Raises:
            NotImplementedError: HttpCrawler 不支持截图.
        """
        msg = "HttpCrawler 不支持截图, 请使用 PlaywrightCrawler"
        raise NotImplementedError(msg)

    @override
    async def evaluate(self, url: str, script: str) -> NoReturn:
        """执行 JavaScript.

        Args:
            url: 页面 URL.
            script: JavaScript 代码.

        Raises:
            NotImplementedError: HttpCrawler 不支持 JS 执行.
        """
        msg = "HttpCrawler 不支持 JS 执行, 请使用 PlaywrightCrawler"
        raise NotImplementedError(msg)

    async def close(self) -> None:
        """关闭爬虫(无资源需要释放)。."""


class _PlaywrightCrawler(CrawlerClient):
    """基于 Playwright 的爬虫,支持动态网页 + Stealth。."""

    def __init__(
        self,
        timeout: int = 30000,
        max_retries: int = 3,
        *,
        headless: bool = True,
        stealth: bool = True,
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.headless = headless
        self.stealth = stealth
        self._playwright: Any = None
        self._browser: Any = None

    async def _ensure_browser(self) -> Any:
        """Ensure browser is started.

        Returns:
            Browser instance.

        Raises:
            RuntimeError: Playwright 未安装时无法启动浏览器。
        """
        if self._browser is None:
            if playwright_async_api is None:
                msg = "PlaywrightCrawler 需要安装 playwright"
                raise RuntimeError(msg)
            self._playwright = await playwright_async_api.async_playwright().start()
            opts: dict[str, Any] = {"headless": self.headless}
            if self.stealth:
                opts["args"] = [
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                ]
            self._browser = await self._playwright.chromium.launch(**opts)
        return self._browser

    @override
    async def fetch(self, url: str) -> str:
        """获取页面 HTML。.

        Args:
            url: 页面 URL.

        Returns:
            str: 页面 HTML 内容.
        """
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.goto(url, timeout=self.timeout)
            return await page.content()
        finally:
            await page.close()
            await context.close()

    @override
    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        """解析 HTML 并提取匹配的元素。.

        Args:
            html: HTML 内容.
            selector: CSS 选择器.

        Returns:
            list[dict[str, Any]]: 匹配元素的列表.
        """
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.set_content(html)
            elements = await page.query_selector_all(selector)
            results: list[dict[str, Any]] = []
            for elem in elements:
                text = await elem.inner_text()
                results.append({
                    "text": text,
                    "html": await elem.inner_html(),
                    "tag": await elem.evaluate("el => el.tagName"),
                })
            return results
        finally:
            await page.close()
            await context.close()

    @override
    async def screenshot(self, url: str) -> bytes:
        """截取页面截图。.

        Args:
            url: 页面 URL.

        Returns:
            bytes: 截图 PNG 二进制数据.
        """
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.goto(url, timeout=self.timeout)
            return await page.screenshot()
        finally:
            await page.close()
            await context.close()

    @override
    async def evaluate(self, url: str, script: str) -> Any:
        """在页面上执行 JavaScript。.

        Args:
            url: 页面 URL.
            script: JavaScript 代码.

        Returns:
            Any: 脚本执行结果.
        """
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.goto(url, timeout=self.timeout)
            return await page.evaluate(script)
        finally:
            await page.close()
            await context.close()

    async def close(self) -> None:
        """关闭浏览器和 Playwright。."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None


HttpCrawler = _HttpCrawler
PlaywrightCrawler = _PlaywrightCrawler


__all__ = ["HttpCrawler", "PlaywrightCrawler"]
