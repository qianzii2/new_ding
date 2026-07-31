# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Crawlers — 外部网页抓取适配器.

设计参考 Crawlee Python 框架理念:
- CrawlerRegistry: 爬虫注册中心, 统一管理所有爬虫
- BaseCrawler: 爬虫基类, 统一定义接口

Protocol:
    - CrawlerClient (corepkg.runtime.ports)

实现:
    - base.py         : CrawlerRegistry + BaseCrawler + IdentityConfig
    - dispatch.py     : 调度系统爬虫 (10.238.1.245) [已注册]
    - reports.py      : 运营平台报表下载 (10.238.0.247:4035) [已注册]
"""

from __future__ import annotations

import asyncio
import json as _json
from abc import ABC
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, override

import aiofiles
from aiofiles import os as aioos

from corepkg.runtime.ports import CrawlerClient

if TYPE_CHECKING:
    from collections.abc import Callable

try:
    import playwright.async_api as playwright_async_api
except ImportError:
    playwright_async_api = None  # type: ignore[assignment]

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
        class DispatchCrawler(BaseCrawler): ...


        # 列出所有爬虫
        for meta in CrawlerRegistry.list_all():
            print(meta.name)

        # 创建实例
        crawler = CrawlerRegistry.create("dispatch", identities=[...])
    """

    _crawlers: ClassVar[dict[str, type[BaseCrawler]]] = {}
    _metas: ClassVar[dict[str, CrawlerMeta]] = {}

    @classmethod
    def register(
        cls,
        name: str | None = None,
        *,
        display_name: str | None = None,
        description: str = "",
        tags: list[str] | None = None,
    ) -> Callable[[C], C]:
        """注册爬虫类到注册中心.

        Args:
            name: 爬虫名称, 默认为类名
            display_name: 显示名称
            description: 描述
            tags: 标签列表

        Returns:
            返回装饰器函数本身 (即被装饰的类)
        """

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
    def get(cls, name: str) -> type[BaseCrawler]:
        """根据名称获取爬虫类.

        Returns:
            对应的爬虫类

        Raises:
            KeyError: 爬虫未注册时抛出
        """
        if name not in cls._crawlers:
            available = ", ".join(cls._crawlers.keys())
            msg = f"爬虫 '{name}' 未注册, 可用: {available}"
            raise KeyError(msg)
        return cls._crawlers[name]

    @classmethod
    def list_all(cls) -> list[CrawlerMeta]:
        """返回所有已注册的爬虫元信息.

        Returns:
            爬虫元信息列表
        """
        return list(cls._metas.values())

    @classmethod
    def list_by_tag(cls, tag: str) -> list[CrawlerMeta]:
        """返回具有指定标签的所有爬虫.

        Returns:
            匹配的爬虫元信息列表
        """
        return [m for m in cls._metas.values() if tag in m.tags]

    @classmethod
    def create(cls, name: str, **kwargs: Any) -> BaseCrawler:
        """创建爬虫实例.

        Returns:
            爬虫实例
        """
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

    统一定义爬虫接口, 支持多身份管理和登录态保持.
    """

    name: str = ""

    def __init__(
        self,
        identities: list[IdentityConfig] | None = None,
        timeout: int = 30000,
        *,
        headless: bool = True,
        stealth: bool = True,
        user_data_dir: str | None = None,
    ) -> None:
        """初始化爬虫.

        Args:
            identities: 身份配置列表
            timeout: 请求超时 (毫秒)
            headless: 是否无头模式运行
            stealth: 是否启用反检测
            user_data_dir: 用户数据目录路径

        Raises:
            RuntimeError: playwright 未安装时抛出
        """
        if playwright_async_api is None:
            msg = "需要安装 playwright: pip install playwright && playwright install chromium"
            raise RuntimeError(msg)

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
        """返回所有已配置身份的名称列表."""
        return list(self.identities.keys())

    async def ensure_session(self, identity: str | None = None) -> _BrowserInstance:
        """确保指定身份的 session 存在, 必要时创建浏览器实例.

        Args:
            identity: 身份名称, 默认为第一个已配置的身份

        Returns:
            该身份的浏览器实例

        Raises:
            ValueError: 未配置任何身份时抛出
        """
        ident = identity or (next(iter(self.identities)) if self.identities else "")
        if not ident:
            msg = "未配置任何身份"
            raise ValueError(msg)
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

    @staticmethod
    async def _save_cookies(inst: _BrowserInstance, path: str) -> None:
        """保存 cookies 到文件."""
        cookies = await inst.context.cookies()
        p = Path(path)
        await aioos.makedirs(p.parent, exist_ok=True)
        text = _json.dumps(cookies, ensure_ascii=False, indent=2)
        async with aiofiles.open(p, "w", encoding="utf-8") as fh:
            await fh.write(text)

    @staticmethod
    async def _load_cookies(inst: _BrowserInstance, path: str) -> bool:
        """从文件加载 cookies.

        Returns:
            是否成功加载
        """
        p = Path(path)
        if not await aioos.path.exists(p):
            return False
        async with aiofiles.open(p, encoding="utf-8") as fh:
            text = await fh.read()
        cookies = _json.loads(text)
        await inst.context.add_cookies(cookies)
        return True

    # ---- CrawlerClient Protocol ----

    @override
    async def fetch(self, url: str, *, identity: str | None = None) -> str:
        """抓取页面内容.

        Args:
            url: 目标 URL 或 HTML 内容
            identity: 使用哪个身份

        Returns:
            页面 HTML 内容
        """
        inst = await self.ensure_session(identity)
        if url.startswith("http"):
            await inst.page.goto(url, timeout=self.timeout)
        else:
            await inst.page.set_content(url)
        return await inst.page.content()

    @staticmethod
    @override
    async def parse(html: str, selector: str) -> list[dict[str, Any]]:
        """用 CSS 选择器解析 HTML.

        Args:
            html: HTML 文本
            selector: CSS 选择器

        Returns:
            匹配元素的列表, 每项含 text/html/tag

        Raises:
            RuntimeError: 未安装 selectolax 时抛出
        """
        if LexborHTMLParser is None:
            msg = "需要安装 selectolax: pip install selectolax"
            raise RuntimeError(msg)
        tree = LexborHTMLParser(html)
        return [
            {
                "text": node.text(deep=True, strip=True),
                "html": node.html,
                "tag": node.tag,
            }
            for node in tree.css(selector)
        ]

    @override
    async def screenshot(self, url: str, *, identity: str | None = None) -> bytes:
        """截取页面截图.

        Args:
            url: 目标 URL
            identity: 使用哪个身份

        Returns:
            PNG 格式的截图二进制数据
        """
        inst = await self.ensure_session(identity)
        await inst.page.goto(url, timeout=self.timeout)
        return await inst.page.screenshot()

    @override
    async def evaluate(self, url: str, script: str, *, identity: str | None = None) -> Any:
        """在页面上下文中执行 JavaScript.

        Args:
            url: 目标 URL
            script: JavaScript 代码
            identity: 使用哪个身份

        Returns:
            脚本执行结果
        """
        inst = await self.ensure_session(identity)
        await inst.page.goto(url, timeout=self.timeout)
        return await inst.page.evaluate(script)

    @override
    async def close(self) -> None:
        """关闭所有浏览器实例, 释放资源."""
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
        """导航到指定 URL.

        Args:
            url: 目标 URL
            identity: 使用哪个身份
        """
        inst = await self.ensure_session(identity)
        await inst.page.goto(url, timeout=self.timeout)

    async def click(self, selector: str, *, identity: str | None = None) -> None:
        """点击匹配选择器的元素.

        Args:
            selector: CSS 选择器
            identity: 使用哪个身份
        """
        inst = await self.ensure_session(identity)
        await inst.page.click(selector, timeout=self.timeout)

    async def fill(self, selector: str, value: str, *, identity: str | None = None) -> None:
        """填写表单字段.

        Args:
            selector: CSS 选择器
            value: 填写的值
            identity: 使用哪个身份
        """
        inst = await self.ensure_session(identity)
        await inst.page.fill(selector, value, timeout=self.timeout)

    async def wait_for_selector(
        self, selector: str, *, identity: str | None = None, timeout_ms: int | None = None
    ) -> None:
        """等待指定选择器的元素出现.

        Args:
            selector: CSS 选择器
            identity: 使用哪个身份
            timeout_ms: 最大等待毫秒数, 默认为 self.timeout
        """
        inst = await self.ensure_session(identity)
        await inst.page.wait_for_selector(selector, timeout=timeout_ms or self.timeout)

    async def get_text(self, selector: str, *, identity: str | None = None) -> str:
        """获取匹配元素的内部文本.

        Args:
            selector: CSS 选择器
            identity: 使用哪个身份

        Returns:
            元素的 inner text
        """
        inst = await self.ensure_session(identity)
        return await inst.page.inner_text(selector)

    async def get_attribute(
        self, selector: str, attr: str, *, identity: str | None = None
    ) -> str | None:
        """获取元素属性的值.

        Args:
            selector: CSS 选择器
            attr: 属性名
            identity: 使用哪个身份

        Returns:
            属性值, 不存在返回 None
        """
        inst = await self.ensure_session(identity)
        return await inst.page.get_attribute(selector, attr)

    async def reload_identity(self, identity: str) -> None:
        """重新加载指定身份的浏览器实例.

        Args:
            identity: 身份名称
        """
        if identity in self._instances:
            inst = self._instances.pop(identity)
            await inst.page.close()
            await inst.context.close()
            await inst.browser.close()

        inst = _BrowserInstance(identity=identity)
        await self._start_browser(inst)
        self._instances[identity] = inst

    def __repr__(self) -> str:
        """返回对象的字符串表示.

        Returns:
            对象的字符串表示
        """
        return f"{self.__class__.__name__}(identities={self.identity_names!r})"
