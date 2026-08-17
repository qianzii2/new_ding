# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 包: 按 capability 拆分 33 个 Intent 类 + 70+ 工厂函数 + stamp_intent.

``AnyIntent`` 联合类型在 ``TYPE_CHECKING`` 块拼装,
避免子模块之间互相反向 import 形成循环;
运行时不会真正触发 ``AnyIntent`` 的 isinstance 检查 (改用 ``singledispatch``).

设计要点:
- Intent 是声明式的, App 层 fan-out 时才真正执行.
- Intent 与 handler 返回值兼容: handler 可返回 Intent 列表, 也可继续用 send.*.
- Event 是 bus 在组件之间流转的, 与 Intent 不同.

Intent 类型安全设计:
    - SendTextIntent/SendImageIntent/SendFileIntent: 具体字段 (完全类型安全)
- AuditLogIntent/RememberIntent/RaiseCommandIntent: payload 用 dict[str, Any]
- 工厂函数是推荐入口; 直接构造各 Intent 子类用于测试/特殊场景.

保持向后兼容: ``from corepkg.contracts.intent import SendTextIntent`` 等
70+ 名字全部 re-export, 调用方路径不变.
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
    RememberIntent,
    RememberPayload,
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
    remember,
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
    # 类型检查期: 完整 AnyIntent 联合;供静态分析使用.
    AnyIntent = (
        SendTextIntent
        | SendImageIntent
        | SendFileIntent
        | AuditLogIntent
        | RememberIntent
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
    # 运行时: 真 isinstance 检查靠 singledispatch, AnyIntent 退化为 Any 避免
    # 巨型联合触发 ImportError 或影响 isinstance 性能.
    AnyIntent = Any  # type: ignore[misc,assignment]


# ---------------------------------------------------------------------------
# ReadStatusResult (dataclass)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReadStatusResult:
    """已读状态查询结果."""

    send_status: str  # "NOT_SEND", "SENDED", "READ"
    read_count: int  # 已读人数
    unread_count: int  # 未读人数
    read_user_ids: list[str]  # 已读用户 ID 列表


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
    "RememberIntent",
    "RememberPayload",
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
    "remember",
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