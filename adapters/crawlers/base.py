# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Crawlers — 外部网页抓取适配器.

设计参考 Crawlee Python 框架理念:
- CrawlerRegistry: 爬虫注册中心，统一管理所有爬虫
- BaseCrawler: 爬虫基类，统一定义接口

Protocol:
    - CrawlerClient (corepkg.runtime.ports)

实现:
    - base.py         : CrawlerRegistry + BaseCrawler + IdentityConfig
    - dispatch.py     : 调度系统爬虫 (10.238.1.245) [已注册]
    - reports.py      : 运营平台报表下载 (10.238.0.247:4035) [已注册]
"""

from __future__ import annotations

import asyncio
from abc import ABC
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, TypeVar

from corepkg.runtime.ports import CrawlerClient

try:
    import playwright.async_api as playwright_async_api
except ImportError:
    playwright_async_api = None

try:
    from selectolax.lexbor import LexborHTMLParser
except ImportError:
    LexborHTMLParser = None


# =============================================================================
# 爬虫注册中心 (参考 Crawlee 理念)
# =============================================================================


@dataclass
class CrawlerMeta:
    """爬虫元信息."""

    name: str
    display_name: str
    description: str = ""
    tags: list[str] = field(default_factory=list)


C = TypeVar("C", bound=type["BaseCrawler"])


class CrawlerRegistry:
    """爬虫注册中心.

    用法::

        @CrawlerRegistry.register(display_name="调度系统", tags=["erp"])
        class DispatchCrawler(BaseCrawler):
            ...

        # 列出所有爬虫
        for meta in CrawlerRegistry.list_all():
            print(meta.name)

        # 创建实例
        crawler = CrawlerRegistry.create("dispatch", identities=[...])
    """

    _crawlers: dict[str, type["BaseCrawler"]] = {}
    _metas: dict[str, CrawlerMeta] = {}

    @classmethod
    def register(
        cls,
        name: str | None = None,
        *,
        display_name: str | None = None,
        description: str = "",
        tags: list[str] | None = None,
    ) -> Callable[[C], C]:
        def decorator(klass: C) -> C:
            crawler_name = name or klass.__name__
            cls._crawlers[crawler_name] = klass
            cls._metas[crawler_name] = CrawlerMeta(
                name=crawler_name,
                display_name=display_name or crawler_name,
                description=description,
                tags=tags or [],
            )
            return klass

        return decorator

    @classmethod
    def get(cls, name: str) -> type["BaseCrawler"]:
        if name not in cls._crawlers:
            available = ", ".join(cls._crawlers.keys())
            raise KeyError(f"爬虫 '{name}' 未注册，可用: {available}")
        return cls._crawlers[name]

    @classmethod
    def list_all(cls) -> list[CrawlerMeta]:
        return list(cls._metas.values())

    @classmethod
    def list_by_tag(cls, tag: str) -> list[CrawlerMeta]:
        return [m for m in cls._metas.values() if tag in m.tags]

    @classmethod
    def create(cls, name: str, **kwargs: Any) -> "BaseCrawler":
        return cls.get(name)(**kwargs)


# =============================================================================
# 身份配置
# =============================================================================


@dataclass
class IdentityConfig:
    """单身份配置."""

    name: str
    login_url: str
    username_selector: str
    password_selector: str
    submit_selector: str
    username: str
    password: str
    cookies_path: str | None = None
    post_login_check_selector: str | None = None


# =============================================================================
# 浏览器实例
# =============================================================================


@dataclass
class _BrowserInstance:
    """单进程 Chromium 实例."""

    identity: str
    browser: Any = field(default=None, init=False)
    context: Any = field(default=None, init=False)
    page: Any = field(default=None, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)


# =============================================================================
# 基础爬虫类
# =============================================================================


class BaseCrawler(ABC, CrawlerClient):
    """爬虫基类 (参考 Crawlee BasicCrawler 理念).

    统一定义爬虫接口，支持多身份管理和登录态保持。
    """

    name: str = ""

    def __init__(
        self,
        identities: list[IdentityConfig] | None = None,
        timeout: int = 30000,
        headless: bool = True,
        stealth: bool = True,
        user_data_dir: str | None = None,
    ) -> None:
        if playwright_async_api is None:
            raise RuntimeError(
                "需要安装 playwright: pip install playwright && playwright install chromium"
            )

        self.identities = {cfg.name: cfg for cfg in (identities or [])}
        self.timeout = timeout
        self.headless = headless
        self.stealth = stealth
        self.user_data_dir = Path(user_data_dir) if user_data_dir else None
        self._instances: dict[str, _BrowserInstance] = {}
        self._playwright: Any = None
        self._lock = asyncio.Lock()

    @property
    def identity_names(self) -> list[str]:
        return list(self.identities.keys())

    async def ensure_session(self, identity: str | None = None) -> _BrowserInstance:
        """确保指定身份的 session 存在."""
        ident = identity or (next(iter(self.identities)) if self.identities else "")
        if not ident:
            raise ValueError("未配置任何身份")
        return await self._ensure_browser(ident)

    async def _ensure_browser(self, identity: str) -> _BrowserInstance:
        if identity in self._instances:
            return self._instances[identity]

        async with self._lock:
            if identity in self._instances:
                return self._instances[identity]

            if self._playwright is None:
                self._playwright = await playwright_async_api.async_playwright().start()

            inst = _BrowserInstance(identity=identity)
            await self._start_browser(inst)
            self._instances[identity] = inst
            return inst

    async def _start_browser(self, inst: _BrowserInstance) -> None:
        opts: dict[str, Any] = {"headless": self.headless}

        if self.stealth:
            opts["args"] = [
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ]

        if self.user_data_dir:
            udir = self.user_data_dir / inst.identity
            udir.mkdir(parents=True, exist_ok=True)
            opts["user_data_dir"] = str(udir)

        inst.browser = await self._playwright.chromium.launch(**opts)
        inst.context = await inst.browser.new_context()
        inst.page = await inst.context.new_page()

        await self._do_login(inst)

    async def _do_login(self, inst: _BrowserInstance) -> None:
        """执行登录流程 (子类可覆盖)."""
        cfg = self.identities.get(inst.identity)
        if cfg is None:
            return

        page = inst.page
        await page.goto(cfg.login_url, timeout=self.timeout)

        if cfg.username_selector:
            await page.fill(cfg.username_selector, cfg.username, timeout=self.timeout)
        if cfg.password_selector:
            await page.fill(cfg.password_selector, cfg.password, timeout=self.timeout)
        if cfg.submit_selector:
            await page.click(cfg.submit_selector, timeout=self.timeout)

        if cfg.post_login_check_selector:
            await page.wait_for_selector(cfg.post_login_check_selector, timeout=self.timeout)

        if cfg.cookies_path:
            await self._save_cookies(inst, cfg.cookies_path)

    async def _save_cookies(self, inst: _BrowserInstance, path: str) -> None:
        import json

        cookies = await inst.context.cookies()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cookies, f, ensure_ascii=False, indent=2)

    async def _load_cookies(self, inst: _BrowserInstance, path: str) -> bool:
        import json

        if not Path(path).exists():
            return False
        with open(path, encoding="utf-8") as f:
            cookies = json.load(f)
        await inst.context.add_cookies(cookies)
        return True

    # ---- CrawlerClient Protocol ----

    async def fetch(self, url: str, *, identity: str | None = None) -> str:
        inst = await self.ensure_session(identity)
        if url.startswith("http"):
            await inst.page.goto(url, timeout=self.timeout)
        else:
            await inst.page.set_content(url)
        return await inst.page.content()

    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        if LexborHTMLParser is None:
            raise RuntimeError("需要安装 selectolax: pip install selectolax")
        tree = LexborHTMLParser(html)
        return [
            {
                "text": node.text(deep=True, strip=True),
                "html": node.html,
                "tag": node.tag,
            }
            for node in tree.css(selector)
        ]

    async def screenshot(self, url: str, *, identity: str | None = None) -> bytes:
        inst = await self.ensure_session(identity)
        await inst.page.goto(url, timeout=self.timeout)
        return await inst.page.screenshot()

    async def evaluate(
        self, url: str, script: str, *, identity: str | None = None
    ) -> Any:
        inst = await self.ensure_session(identity)
        await inst.page.goto(url, timeout=self.timeout)
        return await inst.page.evaluate(script)

    async def close(self) -> None:
        for inst in list(self._instances.values()):
            await inst.page.close()
            await inst.context.close()
            await inst.browser.close()

        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

        self._instances.clear()

    # ---- 便捷方法 ----

    async def navigate(self, url: str, *, identity: str | None = None) -> None:
        inst = await self.ensure_session(identity)
        await inst.page.goto(url, timeout=self.timeout)

    async def click(self, selector: str, *, identity: str | None = None) -> None:
        inst = await self.ensure_session(identity)
        await inst.page.click(selector, timeout=self.timeout)

    async def fill(
        self, selector: str, value: str, *, identity: str | None = None
    ) -> None:
        inst = await self.ensure_session(identity)
        await inst.page.fill(selector, value, timeout=self.timeout)

    async def wait_for_selector(
        self, selector: str, *, identity: str | None = None, timeout: int | None = None
    ) -> None:
        inst = await self.ensure_session(identity)
        await inst.page.wait_for_selector(selector, timeout=timeout or self.timeout)

    async def get_text(self, selector: str, *, identity: str | None = None) -> str:
        inst = await self.ensure_session(identity)
        return await inst.page.inner_text(selector)

    async def get_attribute(
        self, selector: str, attr: str, *, identity: str | None = None
    ) -> str | None:
        inst = await self.ensure_session(identity)
        return await inst.page.get_attribute(selector, attr)

    async def reload_identity(self, identity: str) -> None:
        if identity in self._instances:
            inst = self._instances.pop(identity)
            await inst.page.close()
            await inst.context.close()
            await inst.browser.close()

        inst = _BrowserInstance(identity=identity)
        await self._start_browser(inst)
        self._instances[identity] = inst

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(identities={self.identity_names!r})"
