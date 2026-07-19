"""Playwright 爬虫实现 (生产用)。"""

from __future__ import annotations

from typing import Any

from corepkg.runtime.ports import CrawlerClient


class HttpCrawler(CrawlerClient):
    """基于 aiohttp 的简单 HTTP 爬虫。"""

    def __init__(self, timeout: int = 30, max_retries: int = 3) -> None:
        self.timeout = timeout
        self.max_retries = max_retries

    async def fetch(self, url: str) -> str:
        import aiohttp
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=self.timeout) as resp:
                return await resp.text()

    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        results = []
        for elem in soup.select(selector):
            results.append({
                "text": elem.get_text(),
                "html": str(elem),
                "tag": elem.name,
            })
        return results

    async def screenshot(self, url: str) -> bytes:
        raise NotImplementedError("HttpCrawler 不支持截图，请使用 PlaywrightCrawler")

    async def evaluate(self, url: str, script: str) -> Any:
        raise NotImplementedError("HttpCrawler 不支持 JS 执行，请使用 PlaywrightCrawler")

    async def close(self) -> None:
        pass


class PlaywrightCrawler(CrawlerClient):
    """基于 Playwright 的爬虫,支持动态网页 + Stealth。"""

    def __init__(
        self,
        timeout: int = 30000,
        max_retries: int = 3,
        headless: bool = True,
        stealth: bool = True,
    ) -> None:
        self.timeout = timeout
        self.max_retries = max_retries
        self.headless = headless
        self.stealth = stealth
        self._playwright = None
        self._browser = None

    async def _ensure_browser(self):
        if self._browser is None:
            from playwright.async_api import async_playwright
            self._playwright = await async_playwright().start()
            opts: dict[str, Any] = {"headless": self.headless}
            if self.stealth:
                opts["args"] = [
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                ]
            self._browser = await self._playwright.chromium.launch(**opts)
        return self._browser

    async def fetch(self, url: str) -> str:
        from playwright.async_api import Error as PlaywrightError
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.goto(url, timeout=self.timeout)
            return await page.content()
        finally:
            await page.close()
            await context.close()

    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.set_content(html)
            elements = await page.query_selector_all(selector)
            results = []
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

    async def screenshot(self, url: str) -> bytes:
        browser = await self._ensure_browser()
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.goto(url, timeout=self.timeout)
            return await page.screenshot()
        finally:
            await page.close()
            await context.close()

    async def evaluate(self, url: str, script: str) -> Any:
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
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None


__all__ = ["HttpCrawler", "PlaywrightCrawler"]
