# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Ports - 平台无关抽象层接口定义.

PR-3 引入: platform 层只依赖 Protocol, 不依赖任何 SDK.

注意: Pillar Protocol 定义在 corepkg.crosscutting.pillar, 这里是真正的端口抽象.

此模块在 PR-3 重构后精简为:
- MessageChannel: 消息发送抽象 (BotInstance/ErpInstance 实现)
- EventStream: 事件流抽象 (Source 实现)
- Storage/Cache: 持久化抽象
- CrawlerClient: 爬虫抽象
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from corepkg.contracts.envelope import Envelope


class MessageChannel(Protocol):
    """PR-3: 消息发送抽象. BotInstance / ErpInstance 必须满足此 Protocol."""

    name: str

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        **kw: Any,
    ) -> bool:
        """发送文本消息, 返回是否发送成功."""
        ...

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        """发送图片, 返回是否发送成功."""
        ...

    async def send_file(self, path: str, **kw: Any) -> bool:
        """发送文件, 返回是否发送成功."""
        ...

    async def stop(self) -> None:
        """关闭/释放资源."""
        ...


class EventStream(Protocol):
    """PR-3: 事件流抽象. Source / Stream 类必须满足此 Protocol."""

    name: str

    async def start(
        self,
        on_event: Callable[[Envelope], Awaitable[None]],
    ) -> None:
        """开始事件流, 收到事件调用 on_event."""
        ...

    async def stop(self) -> None:
        """停止事件流."""
        ...


# ---- Persistence / External IO Protocols ----


class CrawlerClient(Protocol):
    """网页抓取抽象. playwright/requests/其它实现任选."""

    async def fetch(self, url: str) -> str:
        """抓取 url 对应的 HTML 文本."""
        ...

    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        """从 HTML 中按 selector 抽取元素列表."""
        ...

    async def screenshot(self, url: str) -> bytes:
        """截取 url 对应页面截图."""
        ...

    async def evaluate(self, url: str, script: str) -> Any:
        """在 url 页面上下文中执行脚本并返回值."""
        ...


class Storage(Protocol):
    """Key-value 文件 / 对象存储抽象."""

    async def save(self, key: str, data: Any) -> None:
        """保存 data 到 key."""
        ...

    async def load(self, key: str) -> Any | None:
        """读取 key 对应的 data, 没有则返回 None."""
        ...


class Cache(Protocol):
    """进程级或远端缓存抽象."""

    async def get(self, key: str) -> Any | None:
        """读取 key 缓存, 没有则返回 None."""
        ...

    async def set(self, key: str, value: Any) -> None:
        """写入 key/value 到缓存."""
        ...

    async def delete(self, key: str) -> None:
        """删除 key 缓存条目."""
        ...


__all__ = [
    "Cache",
    "CrawlerClient",
    "EventStream",
    "MessageChannel",
    "Storage",
]
