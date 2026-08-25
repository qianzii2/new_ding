# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Ports - 平台无关抽象层接口定义.

注意: Pillar Protocol 定义在 corepkg.crosscutting.pillar, 这里是真正的端口抽象.

设计: peer 的公共接口是 ``CoreChannel`` (所有 peer 必须实现), 其余能力拆成
10 个可选 Capability Protocol, 由 ``has_capability()`` duck-typed 检查.
历史上曾有一个 ``MessageChannel`` 超集 Protocol (CoreChannel + 10 个能力)
用于兼容旧 isinstance 检查, 因生产代码已全面改用 has_capability 而删除 --
超集 Protocol 会让 isinstance(peer, MessageChannel) 对"只实现 CoreChannel
的 peer"(如 ErpInstance) 误判, 且能力清单在 Protocol 与 capabilities 模块
重复维护.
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
# EventStream
# ============================================================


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


__all__ = [
    "AICapability",
    "BatchCapability",
    "CardCapability",
    "CoreChannel",
    "DingCapability",
    "DownloadCapability",
    "EmotionCapability",
    "EventStream",
    "GroupCapability",
    "PluginCapability",
    "QueryCapability",
    "RecallCapability",
]
