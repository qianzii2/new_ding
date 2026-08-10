# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Ports - 平台无关抽象层接口定义.

注意: Pillar Protocol 定义在 corepkg.crosscutting.pillar, 这里是真正的端口抽象.

B.1 重构: MessageChannel 拆为 CoreChannel + 10 个 Capability Protocol
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from corepkg.contracts.envelope import Envelope
    from corepkg.contracts.intent import ReadStatusResult


# ============================================================
# CoreChannel - 所有 Peer 必须实现的核心接口
# ============================================================


class CoreChannel(Protocol):
    """所有 Peer 必须实现的核心接口 (4 个方法 + stop)."""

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


# ============================================================
# Capability Protocols (可选能力, 由 has_capability() 检查)
# ============================================================


class DingCapability(Protocol):
    """Ding 强提醒能力 (可选)."""

    async def send_ding(
        self,
        receivers: list[str],
        content: str,
        *,
        remind_type: int = 1,
        call_voice: bool = False,
    ) -> str | None:
        ...

    async def recall_ding(self, ding_id: str) -> bool:
        ...


class QueryCapability(Protocol):
    """已读状态查询能力 (可选)."""

    async def query_read_status(
        self,
        process_query_key: str,
        *,
        window: str | None = None,
    ) -> "ReadStatusResult | None":
        ...

    async def query_ding_read_status(self, open_ding_id: str) -> dict[str, Any] | None:
        ...


class RecallCapability(Protocol):
    """消息撤回能力 (可选)."""

    async def recall_message(
        self,
        message_id: str,
        *,
        msg_type: str = "sampleText",
        window: str | None = None,
    ) -> bool:
        ...

    async def query_private_chat(
        self,
        open_conversation_id: str,
        *,
        cursor: int = 0,
        size: int = 20,
    ) -> dict[str, Any] | None:
        ...


class BatchCapability(Protocol):
    """批量发送/撤回能力 (可选)."""

    async def batch_send_oto(
        self,
        user_ids: list[str],
        msg_key: str,
        msg_param: str,
    ) -> bool:
        ...

    async def batch_recall_group(
        self,
        open_conversation_id: str,
        process_query_keys: list[str],
        chatbot_id: str = "",
    ) -> bool:
        ...

    async def batch_recall_oto(
        self,
        process_query_keys: list[str],
    ) -> bool:
        ...


class CardCapability(Protocol):
    """交互卡片能力 (可选, 需 enable_card_update=True)."""

    async def send_card(
        self,
        template_id: str,
        card_data: dict[str, Any],
        *,
        callback_type: str = "STREAM",
        callback_route_key: str = "",
        at_sender: bool = False,
        at_all: bool = False,
        support_forward: bool = True,
        **kw: Any,
    ) -> str | None:
        ...

    async def update_card(
        self,
        card_instance_id: str,
        card_data: dict[str, Any],
        *,
        callback_route_key: str = "",
    ) -> bool:
        ...

    async def close_card(
        self,
        card_instance_id: str,
        *,
        callback_route_key: str = "",
    ) -> bool:
        ...

    async def streaming_update_card(
        self,
        out_track_id: str,
        content: str = "",
        *,
        guid: str = "",
        key: str = "",
        is_full: bool = False,
        is_finalize: bool = False,
        is_error: bool = False,
    ) -> bool:
        ...

    async def register_card_callback(
        self,
        callback_url: str,
        callback_route_key: str,
        api_secret: str = "",
        *,
        force_update: bool = False,
    ) -> bool:
        ...

    async def create_and_deliver_card(
        self,
        card_template_id: str,
        card_data: dict[str, Any],
        *,
        user_id: str = "",
        out_track_id: str = "",
        open_space_id: str = "",
        callback_route_key: str = "",
        callback_type: str = "STREAM",
        im_robot_open_space_model: dict[str, Any] | None = None,
        im_group_open_space_model: dict[str, Any] | None = None,
    ) -> str | None:
        ...

    async def list_card_templates(
        self,
        template_ids: list[str] | None = None,
    ) -> list[dict[str, Any]] | None:
        ...

    async def get_card_template(
        self,
        template_id: str,
    ) -> dict[str, Any] | None:
        ...


class DownloadCapability(Protocol):
    """文件下载能力 (可选, 需 enable_file_download=True)."""

    async def download_file(
        self,
        message_id: str,
        *,
        save_path: str | None = None,
    ) -> bytes | None:
        ...


class AICapability(Protocol):
    """AI 技能执行能力 (可选)."""

    async def execute_ai_skill(
        self,
        skill_id: str,
        input_data: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        ...


class PluginCapability(Protocol):
    """机器人插件管理能力 (可选)."""

    async def set_robot_plugin(self, plugin_info_list: list[dict[str, Any]]) -> bool:
        ...

    async def query_robot_plugin(self) -> list[dict[str, Any]] | None:
        ...

    async def clear_robot_plugin(self) -> bool:
        ...


class GroupCapability(Protocol):
    """群机器人管理能力 (可选)."""

    async def add_robot_to_group(self, open_conversation_id: str) -> bool:
        ...

    async def get_bot_list_in_group(
        self,
        open_conversation_id: str,
    ) -> list[dict[str, Any]] | None:
        ...

    async def query_bot_instance_in_group(
        self,
        *,
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        ...

    async def manage_single_chat_status(self, status: str) -> bool:
        ...

    async def send_ding_message(
        self,
        ding_template_id: str,
        receiver_user_id_list: list[str],
        *,
        open_conversation_id: str = "",
        content_params: dict[str, Any] | None = None,
    ) -> bool:
        ...


class EmotionCapability(Protocol):
    """表情互动能力 (可选)."""

    async def reply_emotion(
        self,
        open_msg_id: str,
        open_conversation_id: str,
        emotion_type: str,
        emotion_name: str = "",
        text_emotion: dict[str, Any] | None = None,
    ) -> bool:
        ...

    async def recall_emotion(
        self,
        open_msg_id: str,
        open_conversation_id: str,
        emotion_type: str,
        emotion_name: str = "",
        text_emotion: dict[str, Any] | None = None,
    ) -> bool:
        ...


# ============================================================
# MessageChannel (保留兼容)
# ============================================================


class MessageChannel(
    CoreChannel,
    DingCapability,
    QueryCapability,
    RecallCapability,
    BatchCapability,
    CardCapability,
    DownloadCapability,
    AICapability,
    PluginCapability,
    GroupCapability,
    EmotionCapability,
    Protocol,
):
    """所有 Peer 的公共超集 Protocol. 保留以兼容旧 isinstance 检查.

    实际生产代码应针对具体 Capability 做 has_capability() 判断.
    """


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
    "AICapability",
    "BatchCapability",
    "Cache",
    "CardCapability",
    "CoreChannel",
    "CrawlerClient",
    "DingCapability",
    "DownloadCapability",
    "EmotionCapability",
    "EventStream",
    "GroupCapability",
    "MessageChannel",
    "PluginCapability",
    "QueryCapability",
    "RecallCapability",
    "Storage",
]
