# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Group 能力: 群机器人管理 Intent (添加机器人 / 群机器人列表 / 单聊状态)."""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from ._base import Intent


class AddRobotToGroupIntent(Intent, frozen=True, kw_only=True):
    """添加机器人到群意图."""

    kind: Literal["add_robot_to_group"] = "add_robot_to_group"  # type: ignore[assignment]
    open_conversation_id: str = ""


class GetBotListInGroupIntent(Intent, frozen=True, kw_only=True):
    """查询群机器人列表意图."""

    kind: Literal["get_bot_list_in_group"] = "get_bot_list_in_group"  # type: ignore[assignment]
    open_conversation_id: str = ""


class QueryBotInstanceInGroupIntent(Intent, frozen=True, kw_only=True):
    """查询机器人所在群信息意图."""

    kind: Literal["query_bot_instance_in_group"] = "query_bot_instance_in_group"  # type: ignore[assignment]
    page_number: int = 1
    page_size: int = 20


class ManageSingleChatStatusIntent(Intent, frozen=True, kw_only=True):
    """管理单聊机器人状态意图."""

    kind: Literal["manage_single_chat_status"] = "manage_single_chat_status"  # type: ignore[assignment]
    status: str = ""


class SendDingMessageIntent(Intent, frozen=True, kw_only=True):
    """发送 Ding 关联消息意图."""

    kind: Literal["send_ding_message"] = "send_ding_message"  # type: ignore[assignment]
    ding_template_id: str = ""
    receiver_user_id_list: list[str] = []
    open_conversation_id: str = ""
    content_params: dict[str, Any] = msgspec.field(default_factory=dict)


__all__ = [
    "AddRobotToGroupIntent",
    "GetBotListInGroupIntent",
    "ManageSingleChatStatusIntent",
    "QueryBotInstanceInGroupIntent",
    "SendDingMessageIntent",
]