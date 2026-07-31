# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""crawlers/base 模块单元测试."""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from typing import Any

from tests.unit.adapters.asserts import (
    expect_equal,
    expect_false,
    expect_in,
    expect_is,
    expect_is_instance,
    expect_is_not,
    expect_is_not_none,
    expect_is_none,
    expect_len,
    expect_raises,
    expect_true,
)

# ---------------------------------------------------------------------------
# errors
# ---------------------------------------------------------------------------

from adapters.crawlers.base.errors import (
    BrowserError,
    CaptchaError,
    CrawlerError,
    LoginError,
    NetworkError,
    ParseError,
    ProxyError,
    RateLimitError,
    ResourceExhaustedError,
    SessionExpiredError,
)


class _TestCrawlerErrors:
    @staticmethod
    def test_crawler_error_basic() -> None:
        err = CrawlerError("oops")
        expect_equal(str(err), "oops")
        expect_is_none(err.identity)
        expect_is_none(err.url)

    @staticmethod
    def test_crawler_error_with_context() -> None:
        err = CrawlerError("failed", identity="u1", url="http://x.com")
        expect_in("failed", str(err))
        expect_in("identity=u1", str(err))
        expect_in("url=http://x.com", str(err))

    @staticmethod
    def test_login_error_inherits() -> None:
        err = LoginError("bad", identity="u1")
        expect_is_instance(err, CrawlerError)
        expect_equal(err.identity, "u1")

    @staticmethod
    def test_rate_limit_error_has_retry_after() -> None:
        err = RateLimitError("limit", retry_after=60, identity="u1")
        expect_equal(err.retry_after, 60)
        expect_equal(err.identity, "u1")

    @staticmethod
    def test_session_expired_error_inherits() -> None:
        err = SessionExpiredError("expired")
        expect_is_instance(err, CrawlerError)

    @staticmethod
    def test_captcha_error_inherits() -> None:
        err = CaptchaError("captcha")
        expect_is_instance(err, CrawlerError)

    @staticmethod
    def test_network_error_inherits() -> None:
        err = NetworkError("net", url="http://x.com")
        expect_is_instance(err, CrawlerError)
        expect_equal(err.url, "http://x.com")

    @staticmethod
    def test_parse_error_inherits() -> None:
        err = ParseError("bad html")
        expect_is_instance(err, CrawlerError)

    @staticmethod
    def test_proxy_error_inherits() -> None:
        err = ProxyError("bad proxy")
        expect_is_instance(err, CrawlerError)

    @staticmethod
    def test_browser_error_inherits() -> None:
        err = BrowserError("crash")
        expect_is_instance(err, CrawlerError)

    @staticmethod
    def test_resource_exhausted_error_inherits() -> None:
        err = ResourceExhaustedError("no pages")
        expect_is_instance(err, CrawlerError)


# ---------------------------------------------------------------------------
# config
# ---------------------------------------------------------------------------

from adapters.crawlers.base.config import (
    IdentityConfig,
    MetricsConfig,
    ProxyConfig,
    RateLimitConfig,
    RetryConfig,
)


class _TestIdentityConfig:
    @staticmethod
    def test_defaults() -> None:
        cfg = IdentityConfig(name="test", login_url="http://x.com/login")
        expect_equal(cfg.name, "test")
        expect_equal(cfg.login_url, "http://x.com/login")
        expect_equal(cfg.username, "")
        expect_equal(cfg.password, "")
        expect_equal(cfg.proxy, None)


class _TestProxyConfig:
    @staticmethod
    def test_get_proxy_no_proxies() -> None:
        cfg = ProxyConfig()
        expect_is_none(cfg.get_proxy())

    @staticmethod
    def test_get_proxy_single() -> None:
        cfg = ProxyConfig(proxies=["http://p1:8080"])
        expect_equal(cfg.get_proxy(), "http://p1:8080")

    @staticmethod
    def test_get_proxy_rotate_per_request() -> None:
        cfg = ProxyConfig(proxies=["http://p1", "http://p2"], rotate_on="per_request")
        expect_equal(cfg.get_proxy(), "http://p1")
        expect_equal(cfg.get_proxy(), "http://p2")
        expect_equal(cfg.get_proxy(), "http://p1")

    @staticmethod
    def test_get_proxy_skips_failed_per_request() -> None:
        """Bug 1 fix: 失败代理应被跳过, 不再返回."""
        cfg = ProxyConfig(proxies=["http://p1", "http://p2", "http://p3"], rotate_on="per_request")
        expect_equal(cfg.get_proxy(), "http://p1")
        expect_equal(cfg.get_proxy(), "http://p2")
        expect_equal(cfg.get_proxy(), "http://p3")
        cfg.mark_failure("http://p1")
        cfg.mark_failure("http://p1")
        cfg.mark_failure("http://p1")  # 达到 max_failures=3
        expect_equal(cfg.get_proxy(), "http://p2", "失败后应返回 p2, 不是 p1")

    @staticmethod
    def test_get_proxy_returns_none_when_all_fail() -> None:
        """Bug 1 fix: 所有代理都失败时返回 None."""
        cfg = ProxyConfig(proxies=["http://p1", "http://p2"], max_failures=1)
        cfg.mark_failure("http://p1")
        cfg.mark_failure("http://p2")
        expect_is_none(cfg.get_proxy(), "无可用代理时应返回 None")

    @staticmethod
    def test_get_proxy_rotate_per_identity() -> None:
        cfg = ProxyConfig(proxies=["http://p1", "http://p2"], rotate_on="per_identity")
        proxy_a1 = cfg.get_proxy("a")
        proxy_a2 = cfg.get_proxy("a")
        expect_equal(proxy_a1, proxy_a2)
        expect_equal(proxy_a1, "http://p1")

    @staticmethod
    def test_get_proxy_invalid_rotate_on() -> None:
        cfg = ProxyConfig(proxies=["http://p1"], rotate_on="invalid")
        expect_raises(ValueError, cfg.get_proxy)

    @staticmethod
    def test_mark_failure() -> None:
        cfg = ProxyConfig(proxies=["http://p1"], max_failures=3)
        expect_false(cfg.mark_failure("http://p1"), "1st failure below threshold")
        expect_false(cfg.mark_failure("http://p1"), "2nd failure below threshold")
        expect_true(cfg.mark_failure("http://p1"), "3rd failure at threshold")

    @staticmethod
    def test_mark_success_resets_failure() -> None:
        cfg = ProxyConfig(proxies=["http://p1"], max_failures=1)
        cfg.mark_failure("http://p1")
        cfg.mark_success("http://p1")
        expect_equal(cfg._failure_count.get("http://p1"), None)

    @staticmethod
    def test_get_working_proxies() -> None:
        cfg = ProxyConfig(proxies=["http://p1", "http://p2"], max_failures=1)
        cfg.mark_failure("http://p1")
        expect_equal(cfg.get_working_proxies(), ["http://p2"])


class _TestRetryConfig:
    @staticmethod
    def test_get_delay_exponential() -> None:
        cfg = RetryConfig(max_retries=5, base_delay=1.0, exponential_base=2.0, jitter=False)
        expect_equal(cfg.get_delay(0), 1.0)
        expect_equal(cfg.get_delay(1), 2.0)
        expect_equal(cfg.get_delay(2), 4.0)

    @staticmethod
    def test_get_delay_respects_max() -> None:
        cfg = RetryConfig(base_delay=10.0, max_delay=15.0, exponential_base=2.0, jitter=False)
        expect_equal(cfg.get_delay(10), 15.0)

    @staticmethod
    def test_get_delay_with_jitter() -> None:
        cfg = RetryConfig(base_delay=1.0, exponential_base=2.0, jitter=True)
        for _ in range(10):
            d = cfg.get_delay(0)
            expect_true(0.5 <= d <= 1.5, "jitter in range")


class _TestRateLimitConfig:
    @staticmethod
    def test_defaults() -> None:
        cfg = RateLimitConfig()
        expect_equal(cfg.requests_per_minute, 60)
        expect_equal(cfg.requests_per_second, 2)
        expect_equal(cfg.burst_size, 5)


class _TestMetricsConfig:
    @staticmethod
    def test_defaults() -> None:
        cfg = MetricsConfig()
        expect_true(cfg.enabled, "cfg.enabled")
        expect_equal(cfg.prefix, "crawler")


# ---------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------

from adapters.crawlers.base.metrics import MetricsCollector


class _TestMetricsCollector:
    @staticmethod
    def test_inc_basic() -> None:
        mc = MetricsCollector()
        mc.inc("requests_total")
        summary = mc.get_summary()
        expect_equal(summary["counters"]["crawler_requests_total"], 1.0)

    @staticmethod
    def test_inc_with_labels() -> None:
        mc = MetricsCollector()
        mc.inc("requests_total", labels={"status": "200"})
        mc.inc("requests_total", labels={"status": "200"})
        mc.inc("requests_total", labels={"status": "500"})
        summary = mc.get_summary()
        expect_equal(summary["counters"]["crawler_requests_total{status=\"200\"}"], 2.0)
        expect_equal(summary["counters"]["crawler_requests_total{status=\"500\"}"], 1.0)

    @staticmethod
    def test_inc_disabled() -> None:
        mc = MetricsCollector(MetricsConfig(enabled=False))
        mc.inc("requests_total")
        expect_equal(mc.get_summary()["counters"], {})

    @staticmethod
    def test_observe_records_histogram() -> None:
        mc = MetricsCollector()
        mc.observe("latency", 0.1)
        mc.observe("latency", 0.2)
        mc.observe("latency", 0.3)
        summary = mc.get_summary()
        h = summary["histograms"]["crawler_latency"]
        expect_equal(h["count"], 3)
        expect_true(h["p50"] > 0, "p50 > 0")
        expect_true(h["p95"] > 0, "p95 > 0")

    @staticmethod
    def test_observe_disabled() -> None:
        mc = MetricsCollector(MetricsConfig(enabled=False))
        mc.observe("latency", 0.1)
        expect_equal(mc.get_summary()["histograms"], {})

    @staticmethod
    def test_set_gauge() -> None:
        mc = MetricsCollector()
        mc.set_gauge("workers", 5)
        mc.set_gauge("workers", 3)
        summary = mc.get_summary()
        expect_equal(summary["gauges"]["crawler_workers"], 3.0)

    @staticmethod
    def test_dec_gauge() -> None:
        mc = MetricsCollector()
        mc.set_gauge("count", 10)
        mc.dec("count", 3)
        summary = mc.get_summary()
        expect_equal(summary["gauges"]["crawler_count"], 7.0)

    @staticmethod
    def test_to_prometheus_format() -> None:
        mc = MetricsCollector()
        mc.inc("requests_total", labels={"status": "200"})
        mc.set_gauge("workers", 5)
        text = mc.to_prometheus()
        expect_in("crawler_requests_total", text)
        expect_in("crawler_workers", text)

    @staticmethod
    def test_reset_clears_all() -> None:
        mc = MetricsCollector()
        mc.inc("requests_total")
        mc.set_gauge("workers", 5)
        mc.reset()
        summary = mc.get_summary()
        expect_equal(summary["counters"], {})
        expect_equal(summary["gauges"], {})

    @staticmethod
    def test_observe_caps_at_max_samples() -> None:
        """Bug 2 fix: histogram 样本数不超过 MAX_SAMPLES 上限."""
        from adapters.crawlers.base.metrics import MetricsCollector as MC
        cap = MC._HISTOGRAM_MAX_SAMPLES
        mc = MetricsCollector()
        for i in range(cap + 500):
            mc.observe("latency", float(i))
        # 直接访问内部存储验证上限
        expect_equal(
            len(mc._histograms["crawler_latency"]),
            cap,
            f"histogram 不应超过 {cap} 条样本",
        )


# ---------------------------------------------------------------------------
# page_pool
# ---------------------------------------------------------------------------

from adapters.crawlers.base.page_pool import PagePool


class _TestPagePool:
    @staticmethod
    @pytest.mark.asyncio
    async def test_acquire_first_page() -> None:
        mock_context = MagicMock()
        pool = PagePool(mock_context, max_pages=3)

        mock_page = MagicMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        page = await pool.acquire()
        expect_is(page, mock_page)
        expect_equal(pool.total_count, 1)
        expect_equal(pool.active_count, 1)
        expect_equal(pool.available_count, 0)

    @staticmethod
    @pytest.mark.asyncio
    async def test_acquire_reuses_idle_page() -> None:
        mock_context = MagicMock()
        pool = PagePool(mock_context, max_pages=3)

        mock_page1 = MagicMock()
        mock_page2 = MagicMock()
        mock_context.new_page = AsyncMock(side_effect=[mock_page1, mock_page2])

        page1 = await pool.acquire()
        expect_is(page1, mock_page1)

        await pool.release(page1)
        expect_equal(pool.active_count, 0)
        expect_equal(pool.available_count, 1)

        page2 = await pool.acquire()
        expect_equal(page2, mock_page1, "acquire reuses idle page")
        expect_equal(pool.total_count, 1)

    @staticmethod
    @pytest.mark.asyncio
    async def test_acquire_raises_when_full() -> None:
        mock_context = MagicMock()
        mock_page = MagicMock()
        pool = PagePool(mock_context, max_pages=1)
        mock_context.new_page = AsyncMock(return_value=mock_page)

        await pool.acquire()
        from adapters.crawlers.base.errors import ResourceExhaustedError

        import pytest

        with pytest.raises(ResourceExhaustedError):
            await pool.acquire()

    @staticmethod
    @pytest.mark.asyncio
    async def test_release_resets_page_when_flag_set() -> None:
        mock_context = MagicMock()
        mock_page = AsyncMock()
        pool = PagePool(mock_context, max_pages=3)
        mock_context.new_page = AsyncMock(return_value=mock_page)

        await pool.acquire()
        await pool.release(mock_page, reset_page=True)
        mock_page.goto.assert_called_once_with("about:blank")

    @staticmethod
    @pytest.mark.asyncio
    async def test_release_does_not_reset_by_default() -> None:
        mock_context = MagicMock()
        mock_page = AsyncMock()
        pool = PagePool(mock_context, max_pages=3)
        mock_context.new_page = AsyncMock(return_value=mock_page)

        await pool.acquire()
        await pool.release(mock_page)
        mock_page.goto.assert_not_called()

    @staticmethod
    @pytest.mark.asyncio
    async def test_release_all() -> None:
        mock_context = MagicMock()
        pool = PagePool(mock_context, max_pages=3)
        expect_equal(pool.active_count, 0)
        await pool.release_all()
        expect_equal(pool.active_count, 0)

    @staticmethod
    def test_is_full() -> None:
        mock_context = MagicMock()
        pool = PagePool(mock_context, max_pages=2)
        expect_false(pool.is_full(), "pool is not full initially")
        pool._pages.extend([MagicMock(), MagicMock()])
        expect_true(pool.is_full(), "pool is full after adding max pages")


# ---------------------------------------------------------------------------
# rate_limiter
# ---------------------------------------------------------------------------

from adapters.crawlers.base.rate_limiter import RateLimiter


class _TestRateLimiter:
    @staticmethod
    @pytest.mark.asyncio
    async def test_acquire_global() -> None:
        cfg = RateLimitConfig(requests_per_second=10, burst_size=5)
        limiter = RateLimiter(cfg)

        # 突发容量内应立即可用
        wait = await limiter.acquire()
        expect_equal(wait, 0.0)
        expect_equal(await limiter.acquire(), 0.0)

    @staticmethod
    @pytest.mark.asyncio
    async def test_acquire_per_identity_isolation() -> None:
        cfg = RateLimitConfig(requests_per_second=2, burst_size=2)
        limiter = RateLimiter(cfg)

        # identity A 耗尽
        await limiter.acquire(identity="A")
        await limiter.acquire(identity="A")
        # identity B 仍应有令牌
        wait = await limiter.acquire(identity="B")
        expect_equal(wait, 0.0)

    @staticmethod
    @pytest.mark.asyncio
    async def test_try_acquire() -> None:
        cfg = RateLimitConfig(requests_per_second=10, burst_size=1)
        limiter = RateLimiter(cfg)

        expect_true(await limiter.try_acquire(), "first try_acquire succeeds")
        expect_false(await limiter.try_acquire(), "second try_acquire fails")

    @staticmethod
    def test_get_available_tokens() -> None:
        cfg = RateLimitConfig(requests_per_second=2, burst_size=5)
        limiter = RateLimiter(cfg)
        tokens = limiter.get_available_tokens()
        expect_true(0 <= tokens <= 5, "tokens in range")

    @staticmethod
    def test_properties() -> None:
        cfg = RateLimitConfig(requests_per_minute=120, requests_per_second=3, burst_size=7)
        limiter = RateLimiter(cfg)
        expect_equal(limiter.requests_per_minute, 120)
        expect_equal(limiter.requests_per_second, 3)
        expect_equal(limiter.burst_size, 7)


# ---------------------------------------------------------------------------
# lifecycle
# ---------------------------------------------------------------------------

from adapters.crawlers.base.lifecycle import LifecycleManager


class _TestLifecycleManager:
    @staticmethod
    @pytest.mark.asyncio
    async def test_register_and_get() -> None:
        lm = LifecycleManager()
        mock_inst = MagicMock()
        mock_inst.identity = "u1"
        await lm.register("u1", mock_inst)
        expect_equal(lm.active_count, 1)
        expect_is_not_none(await lm.get("u1"), "get returns instance")

    @staticmethod
    @pytest.mark.asyncio
    async def test_remove() -> None:
        lm = LifecycleManager()
        mock_page_pool = AsyncMock()
        mock_inst = MagicMock()
        mock_inst.identity = "u1"
        mock_inst.page_pool = mock_page_pool
        await lm.register("u1", mock_inst)
        result = await lm.remove("u1")
        expect_true(result, "remove returns True")
        expect_equal(lm.active_count, 0)

    @staticmethod
    @pytest.mark.asyncio
    async def test_remove_nonexistent_returns_false() -> None:
        lm = LifecycleManager()
        result = await lm.remove("nonexistent")
        expect_false(result, "remove nonexistent returns False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_max_instances_eviction() -> None:
        lm = LifecycleManager(max_instances=2)
        mock_page_pool = AsyncMock()
        for i in range(3):
            mock_inst = MagicMock()
            mock_inst.identity = f"u{i}"
            mock_inst.last_used = time.monotonic() - i
            mock_inst.page_pool = mock_page_pool
            await lm.register(f"u{i}", mock_inst)
        expect_equal(lm.active_count, 2)

    @staticmethod
    @pytest.mark.asyncio
    async def test_cleanup_idle() -> None:
        lm = LifecycleManager(idle_timeout=0.1)
        mock_page_pool = AsyncMock()
        mock_inst = MagicMock()
        mock_inst.identity = "u1"
        mock_inst.last_used = time.monotonic() - 1.0
        mock_inst.page_pool = mock_page_pool
        await lm.register("u1", mock_inst)

        count = await lm.cleanup_idle()
        expect_equal(count, 1)
        expect_equal(lm.active_count, 0)

    @staticmethod
    @pytest.mark.asyncio
    async def test_shutdown_clears_all() -> None:
        lm = LifecycleManager()
        mock_page_pool = AsyncMock()
        mock_inst = MagicMock()
        mock_inst.identity = "u1"
        mock_inst.page_pool = mock_page_pool
        await lm.register("u1", mock_inst)
        await lm.shutdown()
        expect_equal(lm.active_count, 0)

    @staticmethod
    def test_stats() -> None:
        lm = LifecycleManager(idle_timeout=300, max_instances=20)
        stats = lm.get_all_stats()
        expect_equal(stats["idle_timeout"], 300)
        expect_equal(stats["max_instances"], 20)
        expect_equal(stats["active_count"], 0)

    @staticmethod
    @pytest.mark.asyncio
    async def test_evict_callback_called() -> None:
        """Bug 5 fix: 驱逐时回调被触发, identity 被传入."""
        lm = LifecycleManager()
        mock_page_pool = AsyncMock()
        mock_inst = MagicMock()
        mock_inst.identity = "u1"
        mock_inst.page_pool = mock_page_pool
        await lm.register("u1", mock_inst)

        evicted: list[str] = []

        def on_evict(ident: str) -> None:
            evicted.append(ident)

        lm.add_evict_callback(on_evict)
        await lm.remove("u1")
        expect_equal(evicted, ["u1"], "驱逐时应触发回调")

    @staticmethod
    @pytest.mark.asyncio
    async def test_evict_callback_on_idle_cleanup() -> None:
        """Bug 5 fix: 空闲清理时回调被触发."""
        lm = LifecycleManager(idle_timeout=0.01)
        mock_page_pool = AsyncMock()
        mock_inst = MagicMock()
        mock_inst.identity = "u2"
        mock_inst.last_used = time.monotonic() - 10
        mock_inst.page_pool = mock_page_pool
        await lm.register("u2", mock_inst)

        evicted: list[str] = []

        def on_evict(ident: str) -> None:
            evicted.append(ident)

        lm.add_evict_callback(on_evict)
        await lm.cleanup_idle()
        expect_equal(evicted, ["u2"], "空闲清理时应触发回调")


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------

from adapters.crawlers.base.registry import CrawlerMeta, CrawlerRegistry


class _TestCrawlerRegistry:
    @staticmethod
    def test_register_and_get() -> None:
        CrawlerRegistry._crawlers.clear()
        CrawlerRegistry._metas.clear()

        @CrawlerRegistry.register(name="test_crawler", display_name="测试", tags=["test"])
        class DummyCrawler:
            name = "test_crawler"

        klass = CrawlerRegistry.get("test_crawler")
        expect_is(klass, DummyCrawler)

    @staticmethod
    def test_list_all() -> None:
        CrawlerRegistry._crawlers.clear()
        CrawlerRegistry._metas.clear()

        @CrawlerRegistry.register(name="c1")
        class C1:
            name = "c1"

        @CrawlerRegistry.register(name="c2")
        class C2:
            name = "c2"

        metas = CrawlerRegistry.list_all()
        expect_len(metas, 2)
        names = {m.name for m in metas}
        expect_in("c1", names)
        expect_in("c2", names)

    @staticmethod
    def test_list_by_tag() -> None:
        CrawlerRegistry._crawlers.clear()
        CrawlerRegistry._metas.clear()

        @CrawlerRegistry.register(name="t1", tags=["internal", "fast"])
        class T1:
            name = "t1"

        @CrawlerRegistry.register(name="t2", tags=["external"])
        class T2:
            name = "t2"

        metas = CrawlerRegistry.list_by_tag("internal")
        expect_len(metas, 1)
        expect_equal(metas[0].name, "t1")

    @staticmethod
    def test_unregister() -> None:
        CrawlerRegistry._crawlers.clear()
        CrawlerRegistry._metas.clear()

        @CrawlerRegistry.register(name="u1")
        class U1:
            name = "u1"

        expect_true(CrawlerRegistry.unregister("u1"), "first unregister returns True")
        expect_false(CrawlerRegistry.unregister("u1"), "second unregister returns False")
        expect_false(CrawlerRegistry.unregister("nonexistent"), "unregister nonexistent returns False")

    @staticmethod
    def test_get_unknown_raises() -> None:
        CrawlerRegistry._crawlers.clear()
        CrawlerRegistry._metas.clear()
        expect_raises(KeyError, CrawlerRegistry.get, "does_not_exist")


# ---------------------------------------------------------------------------
# factory
# ---------------------------------------------------------------------------

from adapters.crawlers.base.factory import create_enhanced_crawler, create_simple_crawler


class _TestFactory:
    @staticmethod
    def test_create_enhanced_crawler_sets_name() -> None:
        # 验证 name 参数被传递 (通过反射检查 __init__ 签名)
        import inspect

        sig = inspect.signature(create_enhanced_crawler)
        expect_true("name" in sig.parameters, '"name" in sig.parameters')

    @staticmethod
    def test_create_simple_crawler_signature() -> None:
        import inspect

        sig = inspect.signature(create_simple_crawler)
        expect_true("login_url" in sig.parameters, '"login_url" in sig.parameters')
        expect_true("username" in sig.parameters, '"username" in sig.parameters')
        expect_true("password" in sig.parameters, '"password" in sig.parameters')


# ---------------------------------------------------------------------------
# browser_instance
# ---------------------------------------------------------------------------

from adapters.crawlers.base.browser_instance import BrowserInstance


class _TestBrowserInstance:
    @staticmethod
    def test_touch_updates_last_used() -> None:
        inst = BrowserInstance(identity="u1")
        before = inst.last_used
        time.sleep(0.1)
        inst.touch()
        expect_true(inst.last_used > before, "last_used increased after touch")

    @staticmethod
    def test_increment_requests() -> None:
        inst = BrowserInstance(identity="u1")
        expect_equal(inst.increment_requests(), 1)
        expect_equal(inst.increment_requests(), 2)

    @staticmethod
    def test_idle_seconds_property() -> None:
        inst = BrowserInstance(identity="u1")
        idle = inst.idle_seconds
        expect_true(idle >= 0, "idle_seconds >= 0")

    @staticmethod
    def test_age_seconds_property() -> None:
        inst = BrowserInstance(identity="u1")
        expect_true(inst.age_seconds >= 0, "age_seconds >= 0")

    @staticmethod
    def test_is_alive_default_false() -> None:
        inst = BrowserInstance(identity="u1")
        expect_false(inst.is_alive, "is_alive default is False")

    @staticmethod
    def test_get_stats() -> None:
        inst = BrowserInstance(identity="u1", proxy="http://p1:8080")
        stats = inst.get_stats()
        expect_equal(stats["identity"], "u1")
        expect_equal(stats["proxy"], "http://p1:8080")
        expect_equal(stats["request_count"], 0)

    @staticmethod
    def test_repr() -> None:
        inst = BrowserInstance(identity="u1")
        r = repr(inst)
        expect_in("BrowserInstance", r)
        expect_in("u1", r)


# ---------------------------------------------------------------------------
# BaseCrawler bugs
# ---------------------------------------------------------------------------

from adapters.crawlers.base.crawler import BaseCrawler
from adapters.crawlers.base.config import ProxyConfig


class _TestBaseCrawler:
    @staticmethod
    @pytest.mark.asyncio
    async def test_check_session_valid_is_noop_by_default() -> None:
        """Bug 7 fix: _check_session_valid 默认不做任何事."""
        inst = MagicMock()
        inst.identity = "test"
        crawler = BaseCrawler.__new__(BaseCrawler)
        await crawler._check_session_valid(inst)  # type: ignore[attr-defined]

    @staticmethod
    @pytest.mark.asyncio
    async def test_on_instance_evicted_removes_from_instances() -> None:
        """Bug 5 fix: lifecycle 驱逐回调清理 crawler._instances."""
        crawler = BaseCrawler.__new__(BaseCrawler)
        crawler._instances = {"u1": MagicMock(), "u2": MagicMock()}
        crawler.lifecycle = MagicMock()
        crawler._on_instance_evicted("u1")
        expect_equal(list(crawler._instances.keys()), ["u2"], "u1 应被移除")

    @staticmethod
    @pytest.mark.asyncio
    async def test_do_login_skips_unknown_identity_with_debug_log(caplog: Any) -> None:
        """Bug 9 fix: 未配置的 identity 应跳过登录并打 DEBUG 日志."""
        caplog.set_level("DEBUG")
        crawler = BaseCrawler.__new__(BaseCrawler)
        crawler.identities = {}
        inst = MagicMock()
        inst.identity = "unknown"
        inst.page = MagicMock()

        await crawler._do_login(inst)
        expect_in("unknown", caplog.text)
        inst.page.goto.assert_not_called()

    @staticmethod
    def test_proxy_config_all_failed_returns_none() -> None:
        """Bug 1 fix: 所有代理都失败后 get_proxy 返回 None."""
        cfg = ProxyConfig(proxies=["http://p1", "http://p2"], max_failures=1)
        cfg.mark_failure("http://p1")
        cfg.mark_failure("http://p2")
        expect_is_none(cfg.get_proxy())


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

TestCrawlerErrors = _TestCrawlerErrors
TestIdentityConfig = _TestIdentityConfig
TestProxyConfig = _TestProxyConfig
TestRetryConfig = _TestRetryConfig
TestRateLimitConfig = _TestRateLimitConfig
TestMetricsConfig = _TestMetricsConfig
TestMetricsCollector = _TestMetricsCollector
TestPagePool = _TestPagePool
TestRateLimiter = _TestRateLimiter
TestLifecycleManager = _TestLifecycleManager
TestCrawlerRegistry = _TestCrawlerRegistry
TestFactory = _TestFactory
TestBrowserInstance = _TestBrowserInstance
TestBaseCrawler = _TestBaseCrawler

__all__ = [
    "TestBaseCrawler",
    "TestBrowserInstance",
    "TestCrawlerErrors",
    "TestCrawlerRegistry",
    "TestFactory",
    "TestIdentityConfig",
    "TestLifecycleManager",
    "TestMetricsCollector",
    "TestMetricsConfig",
    "TestPagePool",
    "TestProxyConfig",
    "TestRateLimiter",
    "TestRateLimitConfig",
    "TestRetryConfig",
]
