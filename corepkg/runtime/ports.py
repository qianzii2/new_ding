# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Ports - 平台无关抽象层接口定义.

注意: Pillar Protocol 定义在 corepkg.crosscutting.pillar, 这里是真正的端口抽象.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from corepkg.contracts.envelope import Envelope


class MessageChannel(Protocol):
    """消息发送抽象. BotInstance / ErpInstance 必须满足此 Protocol."""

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
    """事件流抽象. Source / Stream 类必须满足此 Protocol."""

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

    async def fetch(self, url: str, *, identity: str | None = None) -> str:
        """抓取 url 对应的 HTML 文本."""
        ...

    @staticmethod
    async def parse(html: str, selector: str) -> list[dict[str, Any]]:
        """从 HTML 中按 selector 抽取元素列表."""
        ...

    async def screenshot(self, url: str, *, identity: str | None = None) -> bytes:
        """截取 url 对应页面截图."""
        ...

    async def evaluate(self, url: str, script: str, *, identity: str | None = None) -> Any:
        """在 url 页面上下文中执行脚本并返回值."""
        ...

    async def close(self) -> None:
        """关闭/释放爬虫资源."""
        ...


class Storage(Protocol):
    """Key-value 文件 / 对象存储抽象.

    仅暴露 ``save`` / ``load`` / ``delete`` 三个方法,``set`` / ``get``
    别名已删除 (理由: 业务方应在协议层就用统一 API, 不要在实现层
    保留两条等价路径造成 grep / 测试 fixture 分裂).
    """

    async def save(self, key: str, data: Any) -> None:
        """保存 data 到 key.

        实现语义: 含原子写 (tmp + rename) + Hook 副作用, 是比 ``set``
        更具体的 contract.
        """
        ...

    async def load(self, key: str) -> Any | None:
        """读取 key 对应的 data, 没有则返回 None."""
        ...

    async def delete(self, key: str) -> None:
        """删除 key 对应的 data."""
        ...


class Cache(Protocol):
    """进程级或远端缓存抽象 (与 Storage 独立, Redis 风格).

    ``ttl`` 是可选参数, 不传表示永不失效; 接收方按需实现. 历史上
    ``TtlCache.set`` 实现了 ``ttl`` 但 ``Cache`` Protocol 没有声明,
    导致静态检查误报 + 内存实现 ``MemoryCache`` 静默丢弃 ttl --
    Protocol 与实现已经多次打架. 这里把 ``ttl`` 提升到协议层, 所有
    实现必须按需支持 (实现可以是 noop, 但接口要对齐).
    """

    async def get(self, key: str) -> Any | None:
        """读取 key 缓存, 没有则返回 None."""
        ...

    async def set(self, key: str, value: Any, *, ttl: float | None = None) -> None:
        """写入 key/value 到缓存.

        Args:
            key: 缓存键.
            value: 缓存值.
            ttl: 过期秒数, ``None`` 表示永不失效.
        """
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
