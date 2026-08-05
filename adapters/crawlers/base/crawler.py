# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""基础爬虫类.

参考 Crawlee BasicCrawler 理念, 统一定义爬虫接口.
"""

from __future__ import annotations

import asyncio
import json as _json
import time
from abc import ABC
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, override

import aiofiles
from aiofiles import os as aioos

from corepkg.runtime.logging import get_logger
from corepkg.runtime.ports import CrawlerClient

if TYPE_CHECKING:
    from adapters.crawlers.base.config import IdentityConfig

try:
    import playwright.async_api as playwright_async_api
except ImportError:
    playwright_async_api = None  # type: ignore[assignment]

try:
    from selectolax.lexbor import LexborHTMLParser
except ImportError:
    LexborHTMLParser = None

import contextlib

from adapters.crawlers.base.browser_instance import BrowserInstance
from adapters.crawlers.base.config import (
    IdentityConfig,
    MetricsConfig,
    ProxyConfig,
    RateLimitConfig,
    RetryConfig,
)
from adapters.crawlers.base.errors import (
    BrowserError,
    LoginError,
    NetworkError,
    ParseError,
    SessionExpiredError,
)
from adapters.crawlers.base.lifecycle import LifecycleManager
from adapters.crawlers.base.metrics import MetricsCollector
from adapters.crawlers.base.page_pool import PagePool
from adapters.crawlers.base.rate_limiter import RateLimiter

_logger = get_logger(__name__)


# =============================================================================
# 基础爬虫类
# =============================================================================


class BaseCrawler(ABC, CrawlerClient):
    """爬虫基类 (增强版).

    支持的功能:
    - 多 Page 并发
    - 代理轮询
    - 智能重试
    - 速率限制
    - 监控指标
    - 生命周期管理

    用法::

        @CrawlerRegistry.register(name="example")
        class ExampleCrawler(BaseCrawler):
            name = "example"

            async def _do_login(self, inst: BrowserInstance) -> None:
                # 自定义登录逻辑
                ...


        crawler = CrawlerRegistry.create("example", identities=[...])
        html = await crawler.fetch("https://example.com")
        await crawler.close()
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
        proxy_config: ProxyConfig | None = None,
        retry_config: RetryConfig | None = None,
        rate_limit_config: RateLimitConfig | None = None,
        metrics_config: MetricsConfig | None = None,
        max_pages_per_identity: int = 3,
        idle_timeout: float = 300,
        name: str = "",
    ) -> None:
        """初始化爬虫.

        Args:
            identities: 身份配置列表
            timeout: 请求超时 (毫秒)
            headless: 是否无头模式运行
            stealth: 是否启用反检测
            user_data_dir: 用户数据目录路径
            proxy_config: 代理池配置
            retry_config: 重试策略配置
            rate_limit_config: 速率限制配置
            metrics_config: 监控指标配置
            max_pages_per_identity: 每个 identity 的最大 Page 数
            idle_timeout: 空闲实例超时时间 (秒)
        """
        if playwright_async_api is None:
            msg = "需要安装 playwright: pip install playwright && playwright install chromium"
            raise RuntimeError(msg)

        self.identities = {cfg.name: cfg for cfg in (identities or [])}
        self.name = name
        self.timeout = timeout
        self.headless = headless
        self.stealth = stealth
        self.user_data_dir = Path(user_data_dir) if user_data_dir else None
        self._instances: dict[str, BrowserInstance] = {}
        self._playwright: Any = None
        self._lock = asyncio.Lock()

        # 增强功能
        self.proxy_config = proxy_config
        self.retry_config = retry_config or RetryConfig()
        self.rate_limit_config = rate_limit_config or RateLimitConfig()
        self.metrics_config = metrics_config or MetricsConfig()
        self.max_pages_per_identity = max_pages_per_identity
        self.lifecycle = LifecycleManager(idle_timeout=idle_timeout)
        self.lifecycle.add_evict_callback(self._on_instance_evicted)
        self.rate_limiter = RateLimiter(self.rate_limit_config)
        self.metrics = MetricsCollector(self.metrics_config)
        self._is_closing = False

    @property
    def identity_names(self) -> list[str]:
        """返回所有已配置身份的名称列表."""
        return list(self.identities.keys())

    async def ensure_session(self, identity: str | None = None) -> BrowserInstance:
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

    async def _ensure_browser(self, identity: str) -> BrowserInstance:
        """确保浏览器实例存在."""
        if identity in self._instances:
            inst = self._instances[identity]
            inst.touch()
            return inst

        async with self._lock:
            if identity in self._instances:
                return self._instances[identity]

            if self._playwright is None:
                self._playwright = await playwright_async_api.async_playwright().start()

            inst = BrowserInstance(identity=identity)
            await self._start_browser(inst)
            self._instances[identity] = inst
            await self.lifecycle.register(identity, inst)
            return inst

    async def _start_browser(self, inst: BrowserInstance) -> None:
        """启动浏览器."""
        opts: dict[str, Any] = {"headless": self.headless}

        if self.stealth:
            opts["args"] = [
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ]

        # 代理配置
        proxy = self._get_proxy(inst.identity)
        if proxy:
            inst.proxy = proxy
            opts["proxy"] = {"server": proxy}

        if self.user_data_dir:
            udir = self.user_data_dir / inst.identity
            udir.mkdir(parents=True, exist_ok=True)
            opts["user_data_dir"] = str(udir)

        try:
            inst.browser = await self._playwright.chromium.launch(**opts)
        except Exception as e:
            if inst.proxy and self.proxy_config:
                self.proxy_config.mark_failure(inst.proxy)
            raise BrowserError(f"启动浏览器失败: {e}", identity=inst.identity) from e

        try:
            inst.context = await inst.browser.new_context()
        except Exception as e:
            if inst.proxy and self.proxy_config:
                self.proxy_config.mark_failure(inst.proxy)
            with contextlib.suppress(Exception):
                await inst.browser.close()
            raise BrowserError(f"创建浏览器上下文失败: {e}", identity=inst.identity) from e

        # 多 Page 支持
        inst.page_pool = PagePool(inst.context, max_pages=self.max_pages_per_identity)
        inst.page = await inst.context.new_page()

        await self._do_login(inst)

    def _get_proxy(self, identity: str) -> str | None:
        """获取代理."""
        identity_cfg = self.identities.get(identity)
        if identity_cfg and identity_cfg.proxy:
            return identity_cfg.proxy
        if self.proxy_config:
            return self.proxy_config.get_proxy(identity)
        return None

    async def _do_login(self, inst: BrowserInstance) -> None:
        """执行登录流程 (子类可覆盖)."""
        cfg = self.identities.get(inst.identity)
        if cfg is None:
            _logger.debug("身份 %r 未配置登录信息, 跳过登录", inst.identity)
            return

        # 尝试从已有 cookies 文件恢复会话
        if cfg.cookies_path and await self._load_cookies(inst, cfg.cookies_path):
            _logger.debug("身份 %r 从 %r 恢复 cookies 成功", inst.identity, cfg.cookies_path)

        page = inst.page
        try:
            await page.goto(cfg.login_url, timeout=self.timeout)
        except Exception as e:
            raise LoginError(
                f"登录页面加载失败: {e}", identity=inst.identity, url=cfg.login_url
            ) from e

        try:
            if cfg.username_selector:
                await page.fill(cfg.username_selector, cfg.username, timeout=self.timeout)
            if cfg.password_selector:
                await page.fill(cfg.password_selector, cfg.password, timeout=self.timeout)
            if cfg.submit_selector:
                await page.click(cfg.submit_selector, timeout=self.timeout)

            if cfg.post_login_check_selector:
                await page.wait_for_selector(cfg.post_login_check_selector, timeout=self.timeout)
        except Exception as e:
            raise LoginError(f"登录表单操作失败: {e}", identity=inst.identity) from e

        if cfg.cookies_path:
            await self._save_cookies(inst, cfg.cookies_path)
            _logger.debug("身份 %r 登录成功, cookies 保存到 %r", inst.identity, cfg.cookies_path)

    @staticmethod
    async def _save_cookies(inst: BrowserInstance, path: str) -> None:
        """保存 cookies 到文件."""
        cookies = await inst.context.cookies()
        p = Path(path)
        await aioos.makedirs(p.parent, exist_ok=True)
        text = _json.dumps(cookies, ensure_ascii=False, indent=2)
        async with aiofiles.open(p, "w", encoding="utf-8") as fh:
            await fh.write(text)

    @staticmethod
    async def _load_cookies(inst: BrowserInstance, path: str) -> bool:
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

    # ---- 智能重试封装 ----

    async def _with_retry(
        self,
        func: Callable[..., Any],
        *args: Any,
        identity: str | None = None,
        **kwargs: Any,
    ) -> Any:
        """带重试的函数调用.

        Args:
            func: 异步函数
            *args: 位置参数
            identity: 身份标识
            **kwargs: 关键字参数

        Returns:
            函数执行结果
        """
        last_error: Exception | None = None

        for attempt in range(self.retry_config.max_retries):
            try:
                return await func(*args, identity=identity, **kwargs)
            except self.retry_config.retry_on as e:
                last_error = e
                if attempt < self.retry_config.max_retries - 1:
                    delay = self.retry_config.get_delay(attempt)
                    self.metrics.inc(
                        "retry_total",
                        labels={"crawler": self.name, "attempt": str(attempt + 1)},
                    )
                    await asyncio.sleep(delay)
            except Exception:
                raise
        else:
            assert last_error is not None
            raise last_error

    # ---- CrawlerClient Protocol ----

    async def _check_session_valid(self, inst: BrowserInstance) -> None:
        """检查 session 是否仍然有效, 无效则抛出 SessionExpiredError.

        子类可覆盖此方法实现具体的过期检测逻辑.
        默认实现不做检查.
        """

    @override
    async def fetch(self, url: str, *, identity: str | None = None) -> str:
        """抓取页面内容 (带速率限制和重试).

        Args:
            url: 目标 URL 或 HTML 内容
            identity: 使用哪个身份

        Returns:
            页面 HTML 内容
        """
        wait_time = await self.rate_limiter.acquire(identity=identity)
        if wait_time > 0:
            await asyncio.sleep(wait_time)

        resolved_identity = identity or (next(iter(self.identities)) if self.identities else "")
        last_error: Exception | None = None

        for attempt in range(self.retry_config.max_retries):
            try:
                inst = await self.ensure_session(resolved_identity)
                inst.touch()
                inst.increment_requests()

                start_time = time.monotonic()

                if url.startswith("http"):
                    try:
                        await inst.page.goto(url, timeout=self.timeout)
                    except Exception as e:
                        if "net::ERR_" in str(e):
                            raise NetworkError(str(e), identity=resolved_identity, url=url) from e
                        if "timeout" in str(e).lower():
                            raise NetworkError(
                                f"请求超时: {e}", identity=resolved_identity, url=url
                            ) from e
                        raise
                else:
                    await inst.page.set_content(url)

                # 检测 session 是否过期, 子类可通过覆盖 _check_session_valid 实现具体逻辑
                await self._check_session_valid(inst)

                self.metrics.observe(
                    "request_duration_seconds",
                    time.monotonic() - start_time,
                    labels={"crawler": self.name},
                )
                self.metrics.inc(
                    "requests_total", labels={"crawler": self.name, "status": "success"}
                )
                return await inst.page.content()

            except self.retry_config.retry_on as e:
                last_error = e
                if attempt < self.retry_config.max_retries - 1:
                    delay = self.retry_config.get_delay(attempt)
                    self.metrics.inc(
                        "retry_total",
                        labels={"crawler": self.name, "attempt": str(attempt + 1)},
                    )
                    if isinstance(e, SessionExpiredError) and resolved_identity:
                        await self.reload_identity(resolved_identity)
                    await asyncio.sleep(delay)
            except Exception:
                raise
        else:
            assert last_error is not None
            self.metrics.inc("requests_total", labels={"crawler": self.name, "status": "failure"})
            raise last_error

    @staticmethod
    @override
    async def parse(html: str, selector: str) -> list[dict[str, Any]]:
        """用 CSS 选择器解析 HTML.

        Args:
            html: HTML 文本
            selector: CSS 选择器

        Returns:
            匹配元素的列表

        Raises:
            RuntimeError: 未安装 selectolax 时抛出
        """
        if LexborHTMLParser is None:
            msg = "需要安装 selectolax: pip install selectolax"
            raise RuntimeError(msg)
        try:
            tree = LexborHTMLParser(html)
        except Exception as e:
            raise ParseError(f"HTML 解析失败: {e}") from e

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
        inst.touch()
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
            脚本执行结果.
        """
        inst = await self.ensure_session(identity)
        inst.touch()
        await inst.page.goto(url, timeout=self.timeout)
        return await inst.page.evaluate(script)

    @override
    async def close(self) -> None:
        """关闭所有浏览器实例, 释放资源."""
        if self._is_closing:
            return
        self._is_closing = True

        # 停止生命周期管理器(会取消定期清理任务)
        await self.lifecycle.shutdown()

        # 按正确顺序关闭：page -> context -> browser -> playwright
        for inst in list(self._instances.values()):
            if inst.page_pool:
                await inst.page_pool.close_all()
            elif inst.page:
                with contextlib.suppress(Exception):
                    await inst.page.close()
            if inst.context:
                with contextlib.suppress(Exception):
                    await inst.context.close()
            if inst.browser:
                with contextlib.suppress(Exception):
                    await inst.browser.close()

        self._instances.clear()

        # playwright.stop() 放在最后，让它负责释放所有子进程
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

    async def __aenter__(self) -> BaseCrawler:
        """支持 async with 语法."""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """退出时自动关闭资源."""
        if exc_type:
            _logger.warning(
                "Crawler exited with exception: %s: %s",
                exc_type.__name__,
                exc_val,
                exc_info=(exc_type, exc_val, exc_tb),
            )
        await self.close()

    # ---- 多 Page 并发接口 ----

    async def acquire_page(self, *, identity: str | None = None) -> tuple[Any, BrowserInstance]:
        """获取可用 Page (用于并发操作).

        Args:
            identity: 身份名称

        Returns:
            (page, instance) 元组.
        """
        inst = await self.ensure_session(identity)
        inst.touch()
        page = await inst.page_pool.acquire()
        return page, inst

    async def release_page(self, page: Any, *, identity: str | None = None) -> None:
        """释放 Page 回池.

        Args:
            page: 要释放的 Page
            identity: 身份名称
        """
        inst = await self.ensure_session(identity)
        if inst.page_pool:
            await inst.page_pool.release(page)

    # ---- 便捷方法 ----

    async def navigate(self, url: str, *, identity: str | None = None) -> None:
        """导航到指定 URL.

        Args:
            url: 目标 URL
            identity: 使用哪个身份
        """
        inst = await self.ensure_session(identity)
        inst.touch()
        await inst.page.goto(url, timeout=self.timeout)

    async def click(self, selector: str, *, identity: str | None = None) -> None:
        """点击匹配选择器的元素.

        Args:
            selector: CSS 选择器
            identity: 使用哪个身份
        """
        inst = await self.ensure_session(identity)
        inst.touch()
        await inst.page.click(selector, timeout=self.timeout)

    async def fill(self, selector: str, value: str, *, identity: str | None = None) -> None:
        """填写表单字段.

        Args:
            selector: CSS 选择器
            value: 填写的值
            identity: 使用哪个身份
        """
        inst = await self.ensure_session(identity)
        inst.touch()
        await inst.page.fill(selector, value, timeout=self.timeout)

    async def wait_for_selector(
        self, selector: str, *, identity: str | None = None, timeout_ms: int | None = None
    ) -> None:
        """等待指定选择器的元素出现.

        Args:
            selector: CSS 选择器
            identity: 使用哪个身份
            timeout_ms: 最大等待毫秒数
        """
        inst = await self.ensure_session(identity)
        inst.touch()
        await inst.page.wait_for_selector(selector, timeout=timeout_ms or self.timeout)

    async def get_text(self, selector: str, *, identity: str | None = None) -> str:
        """获取匹配元素的内部文本.

        Args:
            selector: CSS 选择器
            identity: 使用哪个身份

        Returns:
            元素的 inner text.
        """
        inst = await self.ensure_session(identity)
        inst.touch()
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
        inst.touch()
        return await inst.page.get_attribute(selector, attr)

    async def reload_identity(self, identity: str) -> None:
        """重新加载指定身份的浏览器实例.

        Args:
            identity: 身份名称
        """
        async with self._lock:
            # 先关闭旧实例, lifecycle.remove 是唯一的关闭入口 (避免重复 close)
            if identity in self._instances:
                self._instances.pop(identity)
                await self.lifecycle.remove(identity)

            # 创建并注册新实例
            inst = BrowserInstance(identity=identity)
            await self._start_browser(inst)
            self._instances[identity] = inst
            await self.lifecycle.register(identity, inst)

    def get_metrics(self) -> dict[str, Any]:
        """获取当前指标快照."""
        return {
            **self.metrics.get_summary(),
            "active_instances": self.lifecycle.active_count,
            "identity_stats": {
                ident: {"requests": inst.request_count, "last_used": inst.last_used}
                for ident, inst in self._instances.items()
            },
        }

    def _on_instance_evicted(self, identity: str) -> None:
        """生命周期管理器驱逐实例时回调, 清理 crawler 端残留引用."""
        self._instances.pop(identity, None)

    def __repr__(self) -> str:
        """返回对象的字符串表示."""
        return f"{self.__class__.__name__}(identities={self.identity_names!r})"
