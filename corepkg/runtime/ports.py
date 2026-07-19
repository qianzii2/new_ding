"""Ports - 平台无关抽象层接口定义。

PR-3 引入:platform 层只依赖 Protocol,不依赖任何 SDK。

注意: Pillar Protocol 定义在 corepkg.crosscutting.pillar,这里是真正的端口抽象。

此模块在 PR-3 重构后精简为:
- MessageChannel: 消息发送抽象 (BotInstance/ErpInstance 实现)
- EventStream: 事件流抽象 (Source 实现)
- Storage/Cache: 持久化抽象
- CrawlerClient: 爬虫抽象
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Protocol

from ..contracts.envelope import Envelope


class MessageChannel(Protocol):
    """PR-3:消息发送抽象。BotInstance / ErpInstance 必须满足此 Protocol。"""

    name: str

    async def send_text(
        self, content: str, *,
        at: list[str] | None = None,
        is_at_all: bool = False, **kw: Any,
    ) -> bool: ...

    async def send_image(self, path_or_url: str, **kw: Any) -> bool: ...
    async def send_file(self, path: str, **kw: Any) -> bool: ...
    async def stop(self) -> None: ...


class EventStream(Protocol):
    """PR-3:事件流抽象。Source / Stream 类必须满足此 Protocol。"""

    name: str

    async def start(
        self,
        on_event: Callable[[Envelope], Awaitable[None]],
    ) -> None: ...

    async def stop(self) -> None: ...


# ---- Persistence / External IO Protocols ----

class CrawlerClient(Protocol):
    """网页抓取抽象。playwright/requests/其它实现任选。"""

    async def fetch(self, url: str) -> str: ...

    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]: ...

    async def screenshot(self, url: str) -> bytes: ...

    async def evaluate(self, url: str, script: str) -> Any: ...


class Storage(Protocol):
    """key-value 文件 / 对象存储抽象。"""

    async def save(self, key: str, data: Any) -> None: ...

    async def load(self, key: str) -> Any | None: ...


class Cache(Protocol):
    """进程级或远端缓存抽象。"""

    async def get(self, key: str) -> Any | None: ...

    async def set(self, key: str, value: Any) -> None: ...

    async def delete(self, key: str) -> None: ...


__all__ = [
    "MessageChannel",
    "EventStream",
    "CrawlerClient",
    "Storage",
    "Cache",
]
