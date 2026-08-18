# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""运营平台爬虫 — 内部报表下载.

功能:
- 自助服务平台登录 (用户名+密码+验证码 OCR)
- 导航到指定报表
- 日期范围选择
- 触发导出并读取下载文件

使用 @CrawlerRegistry.register 注册到爬虫中心。
"""

from __future__ import annotations

import asyncio
import base64
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar, override

import polars as pl

from corepkg.runtime.logging import get_logger

from adapters.crawlers.base import (
    BaseCrawler,
    CrawlerRegistry,
    IdentityConfig,
)

_logger = get_logger(__name__)

# 注意: {{REPORTS_HOST}} 和 {{REPORTS_PORT}} 是部署时模板占位符,
# 由外部部署工具替换为实际值. 不是 Python 运行时替换.
PLATFORM_URL = "http://{{REPORTS_HOST}}:{{REPORTS_PORT}}/cem/custom/system/user/login"
_CAPTCHA_CODE_LENGTH = 4

try:
    import ddddocr as _ddddocr
except ImportError:  # pragma: no cover
    _ddddocr = None  # type: ignore[assignment]


def _get_exclude_labels(report_key: str) -> list[str]:
    """各报表需要取消勾选的标签.

    Returns:
        List of label patterns to exclude.
    """
    exclude_map = {
        "03客服代表工作量": ["日"],
        "服水效能(含帮接)分员工汇总表": ["服水效能"],
        "热线呼入ivr": ["热线呼入ivr"],
        "轮询未接起": ["轮询未接起"],
        "份额数据表": ["份额数据表"],
        "满意度统计表": ["日"],
        "自闭环工单": ["自闭环工单"],
        "人工重复来电分省": ["日累"],
        "重要客户": ["分工号"],
        "省分满意度": ["省分满意度"],
    }
    return exclude_map.get(report_key, [])


# =============================================================================
# 报表配置
# =============================================================================


@dataclass
class ReportConfig:
    """单张报表配置."""

    display_name: str
    download_dir: str = "./downloads"
    file_glob: str = "*.xlsx"

    @property
    def keyword(self) -> str:
        """在平台页面上匹配报表卡片的关键词."""
        return self.display_name


# =============================================================================
# 爬虫类 (已注册到 CrawlerRegistry)
# =============================================================================


@CrawlerRegistry.register(
    name="reports",
    display_name="运营平台报表下载",
    description="内部报表下载爬虫",
    tags=["报表", "内部系统", "数据导出"],
)
class ReportDownloader(BaseCrawler):
    """运营平台报表下载器.

    用法::

        # 通过 Registry 创建
        crawler = CrawlerRegistry.create("reports", identities=[...])

        # 直接使用
        from adapters.crawlers import ReportDownloader

        crawler = ReportDownloader(identities=[...])
        df = await crawler.download("03客服代表工作量", days_ago=1)
    """

    name: str = "reports"

    TABLE_DEFS: ClassVar[dict[str, ReportConfig]] = {
        "03客服代表工作量": ReportConfig("03客服代表工作量"),
        "客服代表接话量": ReportConfig("客服代表接话量"),
        "服水效能(含帮接)分员工汇总表": ReportConfig("服水效能(含帮接)分员工汇总表"),
        "热线呼入ivr": ReportConfig("热线呼入ivr"),
        "轮询未接起": ReportConfig("轮询未接起"),
        "份额数据表": ReportConfig("份额数据表"),
        "满意度统计表": ReportConfig("满意度统计表"),
        "自闭环工单": ReportConfig("自闭环工单"),
        "人工重复来电分省": ReportConfig("人工重复来电分省"),
        "重要客户": ReportConfig("重要客户"),
        "河北直转客服代表接话量": ReportConfig("河北直转客服代表接话量"),
        "省分满意度": ReportConfig("省分满意度"),
    }

    def __init__(
        self,
        identities: list[IdentityConfig] | None = None,
        download_dir: str = "./downloads",
        login_identity: str = "报表下载",
        *,
        ddddocr_beta: bool = True,
        **kwargs: Any,
    ) -> None:
        """Initialize ReportDownloader.

        Args:
            identities: List of identity configurations.
            download_dir: Download directory path.
            login_identity: Identity name for login (default: "报表下载").
            ddddocr_beta: Whether to use beta OCR model.
            **kwargs: Additional keyword arguments.
        """
        super().__init__(identities=identities, **kwargs)
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self._ddddocr = self._init_ocr(beta=ddddocr_beta)
        self._ocr_lock = asyncio.Lock()
        self._login_identity = login_identity

    @staticmethod
    def _init_ocr(*, beta: bool) -> Any:
        """Initialize ddddocr engine.

        Returns:
            DdddOcr instance or None if not installed.
        """
        if _ddddocr is None:
            return None
        return _ddddocr.DdddOcr(beta=beta)

    async def _ocr_verify(self, image_bytes: bytes) -> str:
        """识别验证码 (ddddocr 专门为 4 位字母数字验证码训练).

        Returns:
            Recognized captcha code string.

        Raises:
            RuntimeError: ddddocr not installed.
        """
        if self._ddddocr is None:
            msg = "ddddocr 未安装: pip install ddddocr"
            raise RuntimeError(msg)

        async with self._ocr_lock:
            return self._ddddocr.classification(image_bytes)

    @override
    async def _do_login(self, inst: Any) -> None:
        """Execute login flow with OCR captcha.

        Raises:
            RuntimeError: Login failed after max retries.
        """
        page = inst.page
        await page.goto(PLATFORM_URL, timeout=60000)

        await page.wait_for_selector("#rc-tabs-0-tab-2", timeout=30000)
        await page.click("#rc-tabs-0-tab-2")

        await page.wait_for_selector("#proId", timeout=30000)
        await page.click("#proId")
        await page.wait_for_selector('[title="{{ORG_NAME}}"]', timeout=30000)
        # 注意: {{ORG_NAME}} 是部署时模板占位符, 由外部部署工具替换.
        await page.click('[title="{{ORG_NAME}}"]')

        identity_cfg = self.identities.get(self._login_identity)
        if identity_cfg:
            await page.fill("#userName", identity_cfg.username)
            await page.fill('[placeholder="密码"]', identity_cfg.password)

        max_retries = 5
        for _ in range(max_retries):
            captcha_img = await page.wait_for_selector(".ant-input-suffix img", timeout=10000)
            captcha_src = await captcha_img.get_attribute("src")
            base64_data = captcha_src.split(",")[1]
            image_bytes = base64.b64decode(base64_data)
            code = await self._ocr_verify(image_bytes)

            if len(code) != _CAPTCHA_CODE_LENGTH:
                await captcha_img.click()
                await asyncio.sleep(0.5)
                continue

            await page.fill("#validImg", code)
            await page.click(".ant-form-item-control-content button[type=submit]")

            try:
                await page.wait_for_selector(".ant-menu-title-content", timeout=5000)
            except Exception:
                await page.fill("#validImg", "")
                await captcha_img.click()
                await asyncio.sleep(0.5)
            else:
                return

        msg = "登录失败: 验证码识别重试次数耗尽"
        raise RuntimeError(msg)

    async def _navigate_to_report(self, page: Any, report_key: str) -> None:
        """Navigate to specified report page.

        Raises:
            RuntimeError: Report not found.
        """
        cfg = self.TABLE_DEFS[report_key]

        await page.click('[url="/AnalysisReport"]')
        await page.wait_for_selector('[title="自助服务平台"]', timeout=30000)
        await page.click('[title="自助服务平台"] .ant-menu-title-content')

        await page.wait_for_window_count(2)
        # switch_to.window 期望窗口句柄字符串，不是 Page 对象
        handles = await page.context.pages
        new_page = handles[-1]
        # 切换 page 的上下文到新窗口，后续 page.click 等操作针对新窗口
        await page.switch_to.window(new_page)
        await new_page.bring_to_front()

        await page.click('[role="menubar"]')
        elements = await page.query_selector_all(".v2-tool-bar.el-menu li")
        for el in elements:
            text = await el.inner_text()
            if "仪表板" in text:
                await el.click()
                break

        await page.click("#tab-share")
        await page.wait_for_selector('[class*="card-action"] [title]', timeout=60000)

        while True:
            await self._wait_page_ready(page)

            all_titles = await page.query_selector_all('[class*="card-action"] [title]')
            for title_el in all_titles:
                title_text = await title_el.inner_text()
                if cfg.display_name in title_text:
                    parent = await title_el.evaluate("(el) => el.parentElement.parentElement")
                    await parent.click()
                    return

            next_btn = await page.query_selector(".btn-next")
            if next_btn is None:
                break
            is_disabled = await next_btn.get_attribute("disabled")
            if is_disabled == "true":
                break
            await next_btn.click()
            await asyncio.sleep(1)

        msg = f"未找到报表: {report_key}"
        raise RuntimeError(msg)

    @staticmethod
    async def _wait_page_ready(page: Any, timeout_ms: int = 60000) -> None:
        """Wait for page to be ready.

        Args:
            page: Playwright page object.
            timeout_ms: Timeout in milliseconds.

        Raises:
            TimeoutError: Page load timeout.
        """
        start = time.monotonic()
        while time.monotonic() - start < timeout_ms / 1000:
            spinner = await page.query_selector('[class*="circular"]')
            if spinner is None:
                ready = await page.evaluate("() => document.readyState")
                if ready == "complete":
                    return
            await asyncio.sleep(0.5)
        msg = "页面加载超时"
        raise TimeoutError(msg)

    @staticmethod
    async def _select_date_range(page: Any, days_ago_start: int = 1, days_ago_end: int = 1) -> None:
        """选择日期范围."""
        clear_js = """
        const el = document.querySelector('[placeholder="选择日期"]');
        if (!el) return;
        const parent = el.parentElement;
        const suffix = parent.querySelector('.el-input__suffix .el-input__icon');
        if (suffix) {
            const enter = new MouseEvent("mouseenter", {bubbles: true});
            suffix.dispatchEvent(enter);
            suffix.classList.add("el-icon-circle-close");
            suffix.click();
        }
        """
        await page.evaluate(clear_js)
        await asyncio.sleep(0.5)

        inputs = await page.query_selector_all('[placeholder="选择日期"]')
        for inp in inputs:
            await inp.click()
            await asyncio.sleep(0.3)

        picker = await page.wait_for_selector(".el-date-picker", timeout=5000)
        if "none" in (await picker.get_attribute("style") or ""):
            inputs[0].click()
            picker = await page.wait_for_selector(".el-date-picker", timeout=5000)

        cells = await picker.query_selector_all(".el-date-table__row td")
        today_idx = None
        for idx, cell in enumerate(cells):
            cls = await cell.get_attribute("class") or ""
            if "today" in cls:
                today_idx = idx
                break

        if today_idx is None:
            msg = "页面中未找到今日日期单元格 (class='today'), 日期选择失败"
            raise TimeoutError(msg)

        await cells[max(0, today_idx - days_ago_start)].click()
        await asyncio.sleep(0.5)
        await inputs[1].click()
        await asyncio.sleep(0.5)
        picker2 = await page.wait_for_selector(".el-date-picker", timeout=5000)
        cells2 = await picker2.query_selector_all(".el-date-table__row td")
        await cells2[max(0, today_idx - days_ago_end)].click()
        await asyncio.sleep(0.5)

    @staticmethod
    async def _trigger_export(page: Any, report_key: str) -> None:
        """触发导出按钮."""
        await page.wait_for_selector(".com-btn-query", timeout=30000)
        buttons = await page.query_selector_all(".com-btn-query")
        for btn in buttons:
            text = await btn.inner_text()
            if "查询" in text:
                await btn.click()
                break

        await asyncio.sleep(10)

        export_btns = await page.query_selector_all(".com-btn-query")
        for btn in export_btns:
            text = await btn.inner_text()
            if "导出" in text:
                await btn.click()
                break

        dialog = await page.wait_for_selector('[aria-label="导出数据配置"]', timeout=30000)
        await asyncio.sleep(2)

        labels = await dialog.query_selector_all("li label")
        exclude_patterns = _get_exclude_labels(report_key)
        for label in labels:
            text = await label.inner_text()
            should_exclude = any(p in text for p in exclude_patterns)
            if should_exclude:
                span = await label.query_selector("span")
                if span:
                    await span.click()
        await asyncio.sleep(2)

        footer = await page.query_selector(".export-data-container .bi-dialog-footer span")
        if footer:
            await footer.click()

    @staticmethod
    async def _wait_for_download(
        expected_name: str, download_dir: Path, timeout_ms: int = 120000
    ) -> Path:
        """Wait for download to complete.

        Args:
            expected_name: Expected file name pattern.
            download_dir: Download directory path.
            timeout_ms: Timeout in milliseconds.

        Returns:
            Path to downloaded file.

        Raises:
            TimeoutError: Download timeout.
        """
        deadline = time.monotonic() + timeout_ms / 1000
        while time.monotonic() < deadline:
            files = list(download_dir.glob(expected_name))
            if files:
                return files[0]
            await asyncio.sleep(3)

        msg = f"下载超时: {expected_name}"
        raise TimeoutError(msg)

    async def download(
        self,
        report_key: str,
        days_ago: int = 1,
        days_ago_end: int | None = None,
        identity: str | None = None,
    ) -> pl.DataFrame:
        """下载报表并返回 DataFrame.

        Args:
            report_key: 报表标识(如 "03客服代表工作量").
            days_ago: 数据起始天数(相对于今天).
            days_ago_end: 数据截止天数(默认同 days_ago).
            identity: 身份名称,默认为构造时的 login_identity.

        Returns:
            DataFrame.

        Raises:
            ValueError: 未知报表时抛出.
        """
        if report_key not in self.TABLE_DEFS:
            msg = f"未知报表: {report_key}"
            raise ValueError(msg)

        resolved_identity = identity or self._login_identity
        inst = await self.ensure_session(resolved_identity)
        page = inst.page

        if not await page.query_selector(".ant-menu-title-content"):
            await self._do_login(inst)

        await self._navigate_to_report(page, report_key)

        handles = await page.context.pages
        report_page = handles[-1]
        await report_page.bring_to_front()

        await self._wait_page_ready(report_page)
        await self._select_date_range(report_page, days_ago, days_ago_end or days_ago)
        await self._trigger_export(report_page, report_key)

        cfg = self.TABLE_DEFS[report_key]
        downloaded = await self._wait_for_download(cfg.file_glob, self.download_dir)

        return pl.read_excel(downloaded).with_columns(
            _fetched_at=pl.lit(datetime.now().isoformat()),
            _report_key=pl.lit(report_key),
            _identity=pl.lit(resolved_identity),
        )

    async def download_all(
        self,
        days_ago: int = 1,
        identity: str = "报表下载",
        skip: list[str] | None = None,
    ) -> dict[str, pl.DataFrame]:
        """下载所有报表.

        Args:
            days_ago: 数据起始天数(相对于今天).
            identity: 身份名称.
            skip: 跳过下载的报表 key 列表.

        Returns:
            {report_key: DataFrame}.
        """
        skip = list(skip) if skip else []
        skip.append("线上问题办结")

        results = {}
        for key in self.TABLE_DEFS:
            if key in skip:
                continue
            try:
                df = await self.download(key, days_ago=days_ago, identity=identity)
                results[key] = df
            except Exception as e:
                results[key] = pl.DataFrame({"_error": [str(e)]})

        return results

    @override
    def __repr__(self) -> str:
        """Return string representation.

        Returns:
            String representation of ReportDownloader.
        """
        return f"ReportDownloader(reports={list(self.TABLE_DEFS.keys())})"


__all__ = ["ReportConfig", "ReportDownloader"]
