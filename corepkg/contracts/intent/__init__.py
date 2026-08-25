# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 包: 按 capability 拆分的 Intent 类 + 工厂函数.

设计要点:
- Intent 是声明式的, App 层 fan-out 时才真正执行.
- Intent 与 handler 返回值兼容: handler 可返回 Intent 列表, 也可继续用 send.*.
- 工厂函数是推荐入口; 直接构造各 Intent 子类用于测试/特殊场景.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ._base import Intent, IntentKind, Target
from ._internal import (
    AuditLogIntent,
    AuditLogPayload,
    RaiseCommandIntent,
    RaiseCommandPayload,
)
from .send import (
    SendCardIntent,
    SendDingIntent,
    SendFileIntent,
    SendImageIntent,
    SendTextIntent,
)
from .query import QueryDingReadStatusIntent, QueryReadStatusIntent
from .manage import (
    CloseCardIntent,
    DownloadFileIntent,
    RecallDingIntent,
    RecallMessageIntent,
    UpdateCardIntent,
)
from .batch import (
    BatchRecallGroupIntent,
    BatchRecallOTOIntent,
    BatchSendOTOIntent,
)
from .emotion import RecallEmotionIntent, ReplyEmotionIntent
from .ai_plugin import (
    ClearRobotPluginIntent,
    ExecuteAiSkillIntent,
    QueryRobotPluginIntent,
    SetRobotPluginIntent,
)
from .group import (
    AddRobotToGroupIntent,
    GetBotListInGroupIntent,
    ManageSingleChatStatusIntent,
    QueryBotInstanceInGroupIntent,
    SendDingMessageIntent,
)
from .card_advanced import (
    CreateAndDeliverCardIntent,
    GetCardTemplateIntent,
    ListCardTemplatesIntent,
    RegisterCardCallbackIntent,
    StreamingUpdateCardIntent,
)
from ._stamp import stamp_intent
from ._factories import (
    add_robot_to_group,
    audit_log,
    batch_recall_group,
    batch_recall_oto,
    batch_send_oto,
    clear_robot_plugin,
    close_card,
    create_and_deliver_card,
    download_file,
    execute_ai_skill,
    get_bot_list_in_group,
    get_card_template,
    list_card_templates,
    manage_single_chat_status,
    query_bot_instance_in_group,
    query_ding_read_status,
    query_read_status,
    query_robot_plugin,
    raise_command,
    recall_ding,
    recall_emotion,
    recall_message,
    register_card_callback,
    reply_emotion,
    send_card,
    send_ding,
    send_ding_message,
    send_file,
    send_image,
    send_text,
    set_robot_plugin,
    streaming_update_card,
    update_card,
)

if TYPE_CHECKING:
    AnyIntent = (
        SendTextIntent
        | SendImageIntent
        | SendFileIntent
        | AuditLogIntent
        | RaiseCommandIntent
        | SendDingIntent
        | SendCardIntent
        | QueryReadStatusIntent
        | QueryDingReadStatusIntent
        | RecallMessageIntent
        | UpdateCardIntent
        | CloseCardIntent
        | DownloadFileIntent
        | RecallDingIntent
        | BatchSendOTOIntent
        | BatchRecallGroupIntent
        | BatchRecallOTOIntent
        | ReplyEmotionIntent
        | RecallEmotionIntent
        | ExecuteAiSkillIntent
        | SetRobotPluginIntent
        | QueryRobotPluginIntent
        | ClearRobotPluginIntent
        | AddRobotToGroupIntent
        | GetBotListInGroupIntent
        | QueryBotInstanceInGroupIntent
        | ManageSingleChatStatusIntent
        | SendDingMessageIntent
        | StreamingUpdateCardIntent
        | RegisterCardCallbackIntent
        | CreateAndDeliverCardIntent
        | ListCardTemplatesIntent
        | GetCardTemplateIntent
    )
else:
    AnyIntent = Any


@dataclass(frozen=True)
class ReadStatusResult:
    """已读状态查询结果."""

    send_status: str
    read_count: int
    unread_count: int
    read_user_ids: list[str]


__all__ = [
    "AnyIntent",
    "AddRobotToGroupIntent",
    "AuditLogIntent",
    "AuditLogPayload",
    "BatchRecallGroupIntent",
    "BatchRecallOTOIntent",
    "BatchSendOTOIntent",
    "ClearRobotPluginIntent",
    "CloseCardIntent",
    "CreateAndDeliverCardIntent",
    "DownloadFileIntent",
    "ExecuteAiSkillIntent",
    "GetBotListInGroupIntent",
    "GetCardTemplateIntent",
    "Intent",
    "IntentKind",
    "ListCardTemplatesIntent",
    "ManageSingleChatStatusIntent",
    "QueryBotInstanceInGroupIntent",
    "QueryDingReadStatusIntent",
    "QueryReadStatusIntent",
    "QueryRobotPluginIntent",
    "RaiseCommandIntent",
    "RaiseCommandPayload",
    "ReadStatusResult",
    "RecallDingIntent",
    "RecallEmotionIntent",
    "RecallMessageIntent",
    "RegisterCardCallbackIntent",
    "ReplyEmotionIntent",
    "SendCardIntent",
    "SendDingIntent",
    "SendDingMessageIntent",
    "SendFileIntent",
    "SendImageIntent",
    "SendTextIntent",
    "SetRobotPluginIntent",
    "StreamingUpdateCardIntent",
    "Target",
    "UpdateCardIntent",
    "add_robot_to_group",
    "audit_log",
    "batch_recall_group",
    "batch_recall_oto",
    "batch_send_oto",
    "clear_robot_plugin",
    "close_card",
    "create_and_deliver_card",
    "download_file",
    "execute_ai_skill",
    "get_bot_list_in_group",
    "get_card_template",
    "list_card_templates",
    "manage_single_chat_status",
    "query_bot_instance_in_group",
    "query_ding_read_status",
    "query_read_status",
    "query_robot_plugin",
    "raise_command",
    "recall_ding",
    "recall_emotion",
    "recall_message",
    "register_card_callback",
    "reply_emotion",
    "send_card",
    "send_ding",
    "send_ding_message",
    "send_file",
    "send_image",
    "send_text",
    "set_robot_plugin",
    "stamp_intent",
    "streaming_update_card",
    "update_card",
]