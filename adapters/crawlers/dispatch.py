# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""调度系统爬虫 — 内部运营平台数据抓取.

使用 @CrawlerRegistry.register 注册到爬虫中心.
"""

from __future__ import annotations

import asyncio
import json
import urllib.parse
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, TypeVar, override

import msgspec
import polars as pl
import requests

from adapters.crawlers.base import (
    BaseCrawler,
    CrawlerRegistry,
    IdentityConfig,
)
from adapters.crawlers.base.errors import SessionExpiredError
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from adapters.crawlers.base.browser_instance import BrowserInstance

_T = TypeVar("_T")


def _parse_dispatch_json(json_text: str, fetched_at: str) -> pl.DataFrame:
    """使用 msgspec (C 实现) 解析 JSON 响应为 DataFrame."""
    data = msgspec.json.decode(json_text)
    rows = data.get("data", []) if isinstance(data, dict) else []
    if not rows:
        return pl.DataFrame()
    return pl.DataFrame(rows).with_columns(pl.lit(fetched_at).alias("_fetched_at"))


_logger = get_logger(__name__)

# 注意: {{DISPATCH_HOST}} 是部署时模板占位符, 由外部部署工具替换为实际主机地址.
# 不是 Python 运行时替换, 也不是未完成的功能.
BASE_URL = "http://{{DISPATCH_HOST}}"
QUEUE_API = f"{BASE_URL}/yy/cmos-sdp/callInSkill/getSkillGroup"
LOGIN_SKILL_API = f"{BASE_URL}/yy/cmos-sdp/agentOpera/getLoginSkillIds"
TOUCH_API = f"{BASE_URL}/yy/cmos-sdp/reportForm/getDailyTouch"
TOUCH_RECORD_API = f"{BASE_URL}/yy/cmos-sdp/reportForm/getTouchRecord"
_DEFAULT_CONCURRENCY = 8


_SESSION_EXPIRY_SECONDS = 3600  # 会话有效期 1 小时


def _is_session_expired(session: DispatchSession) -> bool:
    """检查会话是否接近过期."""
    fetched = datetime.fromisoformat(session.fetched_at)
    age = (datetime.now() - fetched).total_seconds()
    return age > _SESSION_EXPIRY_SECONDS


@dataclass
class DispatchSession:
    """调度系统会话信息."""

    permission_sec_cert_session: str
    agent_code: str
    guid: str
    sharding_id: str
    tenant_id: str
    user_id: str
    login_skill_ids: str
    fetched_at: str


async def _extract_session(page: Any) -> DispatchSession | None:
    """从页面 sessionStorage/localStorage 提取会话信息.

    注意: 不可写成 ``page.evaluate("() => sessionStorage")`` 直接返回 Storage 对象 ——
    Playwright 按 JSON 序列化 Storage 时得到 ``{}`` (数据在内部 slot, 无可枚举自有属性),
    必须用 ``JSON.stringify`` 包装后再自行 ``json.loads``. 同时 evaluate 返回 coroutine,
    必须 await (曾因漏 await 使本函数永远返回 None, 异常被 except 吞掉).
    """
    try:
        session_storage = json.loads(await page.evaluate("() => JSON.stringify(sessionStorage)"))
        local_storage = json.loads(await page.evaluate("() => JSON.stringify(localStorage)"))

        soft_phone_info = json.loads(local_storage.get("softPhoneAuthInfo", "{}"))
        session = session_storage.get("permissionSecCertSession", "")

        if not session:
            return None

        return DispatchSession(
            permission_sec_cert_session=session,
            agent_code=soft_phone_info.get("agentCode", ""),
            guid=soft_phone_info.get("guid", ""),
            sharding_id=local_storage.get("shardingId", ""),
            tenant_id=local_storage.get("tenantId", ""),
            user_id=local_storage.get("userId", ""),
            login_skill_ids="",
            fetched_at=datetime.now().isoformat(),
        )
    except Exception:
        _logger.debug("从页面提取会话信息失败", exc_info=True)
        return None


def _build_headers(session: DispatchSession) -> dict[str, str]:
    return {
        "Host": "{{DISPATCH_HOST}}",
        "Connection": "keep-alive",
        "Accept": "*/*",
        "X-Requested-With": "XMLHttpRequest",
        "Authorization": f"Bearer {session.permission_sec_cert_session}",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0"
        ),
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Origin": BASE_URL,
        "Referer": (
            f"{BASE_URL}/yy/qvsdp/html/cmos/scenedispatch/qydispatch/"
            "controller/skilltargetmonitor/hotmonitor.html"
        ),
        "Accept-Encoding": "gzip, deflate",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7,en-US;q=0.6",
    }


def _form_encode(data: dict[str, Any]) -> str:
    """URL-encode a dictionary into form format.

    Args:
        data: Dictionary to encode.

    Returns:
        URL-encoded string in key=value&key=value format.
    """
    return urllib.parse.urlencode(data, safe="")


def fetch_queue_status(
    session: DispatchSession,
    skill_group_ids: list[str],
) -> pl.DataFrame:
    """Fetch the current queue status for skill groups.

    Args:
        session: Dispatch session with authentication.
        skill_group_ids: List of skill group IDs to query.

    Returns:
        Polars DataFrame with queue metrics (group_name, queue_size, etc.).
    """
    form = {
        "jsessionId": session.permission_sec_cert_session,
        "agentId": session.agent_code,
        "guid": session.guid,
        "tenantId": session.tenant_id,
        "shardingId": session.sharding_id,
        "vdnId": "7",
        "userId": session.user_id,
        "showSkillGroupz": urllib.parse.quote("[" + ",".join(skill_group_ids) + "]"),
    }

    resp = requests.post(
        QUEUE_API,
        headers=_build_headers(session),
        data=_form_encode(form),
        timeout=30,
    )
    resp.raise_for_status()
    # corecore 加速: simd-json 解析 + 列优先 Polars
    return _parse_dispatch_json(resp.text, session.fetched_at)


def fetch_daily_touch(
    session: DispatchSession,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    rows: int = 200,
) -> pl.DataFrame:
    """Fetch daily touch records for the specified time range.

    If start_time or end_time is not provided, defaults to:
    - start_time: yesterday 22:00
    - end_time: today 08:00

    Args:
        session: Dispatch session with authentication.
        start_time: Start of the time range (default: yesterday 22:00).
        end_time: End of the time range (default: today 08:00).
        rows: Maximum number of records to return (default: 200).

    Returns:
        Polars DataFrame with daily touch records.
    """
    if start_time is None:
        yesterday = datetime.now() - timedelta(days=1)
        start_time = yesterday.replace(hour=22, minute=0, second=0, microsecond=0)

    if end_time is None:
        today = datetime.now()
        end_time = today.replace(hour=8, minute=0, second=0, microsecond=0)
        if today.hour < _DEFAULT_CONCURRENCY:
            end_time = (today - timedelta(days=1)).replace(hour=8)

    params = {
        "startTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
        "endTime": end_time.strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
        "page": 1,
    }

    resp = requests.get(
        TOUCH_API,
        headers=_build_headers(session),
        params=params,
        timeout=30,
    )
    resp.raise_for_status()
    # corecore 加速
    return _parse_dispatch_json(resp.text, session.fetched_at)


def fetch_touch_records(
    session: DispatchSession,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    org_id_map: dict[str, str] | None = None,
    pattern: str = "",
    *,
    page: int = 1,
    rows: int = 200,
) -> pl.DataFrame:
    """Fetch detailed touch records with pagination.

    Args:
        session: Dispatch session with authentication.
        start_time: Start of the time range.
        end_time: End of the time range.
        org_id_map: Optional mapping of organization IDs.
        pattern: Optional search pattern.
        page: Page number for pagination (default: 1).
        rows: Number of rows per page (default: 200).

    Returns:
        Polars DataFrame with touch record details.
    """
    form: dict[str, Any] = {
        "page": page,
        "rows": rows,
    }
    if start_time:
        form["startTime"] = start_time.strftime("%Y-%m-%d %H:%M:%S")
    if end_time:
        form["endTime"] = end_time.strftime("%Y-%m-%d %H:%M:%S")
    if org_id_map:
        form["orgIdMap"] = json.dumps(org_id_map)
    if pattern:
        form["pattern"] = pattern

    resp = requests.post(
        TOUCH_RECORD_API,
        headers=_build_headers(session),
        data=_form_encode(form),
        timeout=30,
    )
    resp.raise_for_status()
    # corecore 加速
    return _parse_dispatch_json(resp.text, session.fetched_at)


def fetch_login_skill_ids(session: DispatchSession) -> list[str]:
    """Fetch the list of login skill IDs for the current agent.

    Args:
        session: Dispatch session with authentication.

    Returns:
        List of skill IDs as strings.
    """
    form = {
        "agentId": session.agent_code,
        "guid": session.guid,
        "jsessionId": session.permission_sec_cert_session,
    }

    resp = requests.post(
        LOGIN_SKILL_API,
        headers=_build_headers(session),
        data=_form_encode(form),
        timeout=15,
    )
    resp.raise_for_status()

    data = resp.json()
    skill_ids = data.get("data", [])
    return [str(sid) for sid in skill_ids]


@CrawlerRegistry.register(
    name="dispatch",
    display_name="调度系统爬虫",
    description="内部运营平台数据抓取",
    tags=["erp", "内部系统", "排队监控"],
)
class DispatchCrawler(BaseCrawler):
    """调度系统爬虫.

    用法::

        crawler = CrawlerRegistry.create("dispatch", identities=[...])
        session = await crawler.ensure_session()
        df = crawler.fetch_queue_status(["2410161517348874", ...])
    """

    name: str = "dispatch"

    def __init__(
        self,
        identities: list[IdentityConfig] | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the DispatchCrawler.

        Args:
            identities: Optional list of identity configurations.
            **kwargs: Additional keyword arguments passed to base class.
        """
        super().__init__(identities=identities, **kwargs)
        self._sessions: dict[str, DispatchSession] = {}

    @override
    async def ensure_session(self, identity: str | None = None) -> BrowserInstance:
        """确保指定身份的浏览器实例存在 (返回 BrowserInstance).

        如需 DispatchSession，请使用 ensure_dispatch_session()。
        """
        return await super().ensure_session(identity)

    @override
    async def _check_session_valid(self, inst: BrowserInstance) -> None:
        """检查 session 是否过期, 过期则抛出 SessionExpiredError."""
        session = await _extract_session(inst.page)
        if session is None:
            ident = inst.identity or next(iter(self.identities))
            msg = f"无法从 {ident} 提取会话信息, session 可能已失效"
            raise SessionExpiredError(msg, identity=ident)
        self._sessions[inst.identity or ""] = session

    async def ensure_dispatch_session(self, identity: str | None = None) -> DispatchSession:
        """确保有效的 DispatchSession (提取自页面).

        Args:
            identity: Optional identity identifier.

        Returns:
            DispatchSession with valid authentication tokens.

        Raises:
            RuntimeError: If session extraction fails or user is not logged in.
        """
        inst = await super().ensure_session(identity)
        session = await _extract_session(inst.page)
        if session is None:
            ident = identity or next(iter(self.identities))
            msg = f"无法从 {ident} 提取会话信息,请确认已成功登录"
            raise RuntimeError(msg)
        self._sessions[identity or ""] = session
        return session

    def get_session(self, identity: str | None = None) -> DispatchSession | None:
        """Get the cached session for the given identity.

        Args:
            identity: Optional identity identifier.

        Returns:
            DispatchSession if found, None otherwise.
        """
        return self._sessions.get(identity or "")

    async def _fetch_queue_status_async(
        self, session: DispatchSession, skill_group_ids: list[str]
    ) -> pl.DataFrame:
        return await asyncio.to_thread(fetch_queue_status, session, skill_group_ids)

    async def _fetch_daily_touch_async(
        self,
        session: DispatchSession,
        start_time: datetime | None,
        end_time: datetime | None,
        rows: int,
    ) -> pl.DataFrame:
        return await asyncio.to_thread(
            fetch_daily_touch, session, start_time, end_time, rows
        )

    async def _fetch_touch_records_async(
        self,
        session: DispatchSession,
        start_time: datetime | None,
        end_time: datetime | None,
        org_id_map: dict[str, str] | None,
        pattern: str,
        *,
        page: int,
        rows: int,
    ) -> pl.DataFrame:
        return await asyncio.to_thread(
            fetch_touch_records, session, start_time, end_time, org_id_map, pattern, page=page, rows=rows
        )

    async def _fetch_login_skill_ids_async(self, session: DispatchSession) -> list[str]:
        return await asyncio.to_thread(fetch_login_skill_ids, session)

    def _run_sync(self, coro: Awaitable[_T]) -> _T:
        """在非 async context 中运行协程; 在 async context 中抛出明确的错误."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        else:
            msg = (
                f"{self.__class__.__name__}.fetch_*() 在 async 上下文中不可用; "
                "请使用 async 变体方法 (await the async version)"
            )
            raise RuntimeError(msg)

    def fetch_queue_status(
        self, skill_group_ids: list[str], identity: str | None = None
    ) -> pl.DataFrame:
        session = self._sessions.get(identity or "")
        if session is None:
            msg = "请先调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        if _is_session_expired(session):
            msg = "会话已过期,请重新调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        return self._run_sync(
            self._fetch_queue_status_async(session, skill_group_ids)
        )

    def fetch_daily_touch(
        self,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        rows: int = 200,
        identity: str | None = None,
    ) -> pl.DataFrame:
        session = self._sessions.get(identity or "")
        if session is None:
            msg = "请先调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        if _is_session_expired(session):
            msg = "会话已过期,请重新调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        return self._run_sync(
            self._fetch_daily_touch_async(session, start_time, end_time, rows)
        )

    def fetch_touch_records(
        self,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        org_id_map: dict[str, str] | None = None,
        pattern: str = "",
        *,
        page: int = 1,
        rows: int = 200,
        identity: str | None = None,
    ) -> pl.DataFrame:
        session = self._sessions.get(identity or "")
        if session is None:
            msg = "请先调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        if _is_session_expired(session):
            msg = "会话已过期,请重新调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        return self._run_sync(
            self._fetch_touch_records_async(
                session, start_time, end_time, org_id_map, pattern, page=page, rows=rows
            )
        )

    def fetch_login_skill_ids(self, identity: str | None = None) -> list[str]:
        session = self._sessions.get(identity or "")
        if session is None:
            msg = "请先调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        if _is_session_expired(session):
            msg = "会话已过期,请重新调用 ensure_dispatch_session()"
            raise RuntimeError(msg)
        return self._run_sync(self._fetch_login_skill_ids_async(session))


__all__ = [
    "DispatchCrawler",
    "DispatchSession",
    "fetch_daily_touch",
    "fetch_login_skill_ids",
    "fetch_queue_status",
    "fetch_touch_records",
]
