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

import msgspec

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


# ---------------------------------------------------------------------------
# stamp_intent 工具
# ---------------------------------------------------------------------------


def stamp_intent(
    intent: Intent,
    *,
    env_id: str = "",
    trace_id: str = "",
    fallback_target: Target | None = None,
) -> Intent:
    """回填 ``env_id`` / ``trace_id``, ``target`` 缺省时按 ``fallback_target`` 兜底.

    三处独立判断"仅当空才回填",避免覆盖上游已设置的值:
    - ``env_id``: 空字符串才回填 (handler 主动设置的优先);
    - ``trace_id``: 空字符串才回填, 且传入值非空;
    - ``target``: Intent.target 为 None 时, 用 ``fallback_target`` 兜底 (handler spec 的
      ``send_to`` 列表就是给这条路径用).

    ``Intent`` 是 ``frozen=True``, 用 ``msgspec.structs.replace`` 构造新实例; 当三个字段
    都不需要更新时直接返回原对象, 避免无谓拷贝.

    统一入口: 所有 Intent stamp 逻辑集中于此函数。调用方传入
    ``env_id`` / ``trace_id`` / ``fallback_target`` 即可完成元信息注入。

    Args:
        intent: 待回填的 Intent.
        env_id: 上游 envelope.id; 仅在 ``intent.env_id`` 为空时回填.
        trace_id: 上游 trace_id; 仅在 ``intent.trace_id`` 为空时回填.
        fallback_target: ``intent.target`` 为 None 时的兜底目标; None 表示不兜底.

    Returns:
        Intent: 已注入元信息的新 Intent (若原本已存在则保留原值; 否则返回新构造实例).
    """
    updates: dict[str, Any] = {}
    if env_id and not intent.env_id:
        updates["env_id"] = env_id
    if trace_id and not intent.trace_id:
        updates["trace_id"] = trace_id
    if intent.target is None and fallback_target is not None:
        updates["target"] = fallback_target
    if not updates:
        return intent
    return msgspec.structs.replace(intent, **updates)


# ---------------------------------------------------------------------------
# 工厂函数 (按 capability 分组)
# ---------------------------------------------------------------------------


# ----- send (text/image/file) -----


def send_text(
    text: str,
    target: Target | None = None,
    *,
    at: list[str] | None = None,
    is_at_all: bool = False,
    trace_id: str = "",
    env_id: str = "",
) -> SendTextIntent:
    """构造 send_text 意图 (类型安全)."""
    return SendTextIntent(
        target=target,
        text=text,
        at=at if at is not None else [],
        is_at_all=is_at_all,
        trace_id=trace_id,
        env_id=env_id,
    )


def send_image(
    path_or_url: str,
    target: Target | None = None,
    *,
    trace_id: str = "",
    env_id: str = "",
) -> SendImageIntent:
    """构造 send_image 意图 (类型安全)."""
    return SendImageIntent(
        target=target,
        path_or_url=path_or_url,
        trace_id=trace_id,
        env_id=env_id,
    )


def send_file(
    path: str,
    target: Target | None = None,
    *,
    trace_id: str = "",
    env_id: str = "",
) -> SendFileIntent:
    """构造 send_file 意图 (类型安全)."""
    return SendFileIntent(
        target=target,
        path=path,
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- internal (audit_log/remember/raise_command) -----


def audit_log(
    action: str,
    *,
    trace_id: str = "",
    env_id: str = "",
    **fields: Any,
) -> AuditLogIntent:
    """构造 audit_log 意图."""
    payload = {"action": action, **fields}
    return AuditLogIntent(
        trace_id=trace_id,
        env_id=env_id,
        payload=payload,
    )


def remember(
    key: str,
    value: Any,
    *,
    ttl: int | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> RememberIntent:
    """构造 remember 意图 (非发送类占位).

    注意: 该 Intent 目前无副作用 -- ``apply_intents`` 仅计 ``succeeded=1``,
    不写任何缓存 (见 ``RememberIntent`` 类注释). 需要持久化请用 ``audit_log``
    或经 deps 注入 Cache 直接写.
    """
    payload: dict[str, Any] = {"key": key, "value": value}
    if ttl is not None:
        payload["ttl"] = ttl
    return RememberIntent(
        trace_id=trace_id,
        env_id=env_id,
        payload=payload,
    )


def raise_command(
    cmd: Any,
    *,
    trace_id: str = "",
    env_id: str = "",
) -> RaiseCommandIntent:
    """构造 raise_command 意图."""
    return RaiseCommandIntent(
        kind="raise_command",
        trace_id=trace_id,
        env_id=env_id,
        payload={"command": cmd},
    )


# ----- send (ding/card) -----


def send_ding(
    receivers: list[str],
    content: str,
    *,
    remind_type: int = 1,
    call_voice: bool = False,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> SendDingIntent:
    """构造 send_ding 意图.

    钉钉 Ding 是强提醒，会持续通知直到用户点击查看。
    用于紧急订单、值班换班等必须送达的场景。
    """
    return SendDingIntent(
        target=target,
        receivers=receivers,
        content=content,
        remind_type=remind_type,
        call_voice=call_voice,
        trace_id=trace_id,
        env_id=env_id,
    )


def send_card(
    template_id: str,
    card_data: dict[str, Any],
    *,
    callback_type: str = "STREAM",
    callback_route_key: str = "",
    at_sender: bool = False,
    at_all: bool = False,
    support_forward: bool = True,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> SendCardIntent:
    """构造 send_card 意图.

    钉钉卡片支持按钮点击回调，可用于订单确认、换班审批等场景。
    """
    return SendCardIntent(
        target=target,
        template_id=template_id,
        card_data=card_data,
        callback_type=callback_type,
        callback_route_key=callback_route_key,
        at_sender=at_sender,
        at_all=at_all,
        support_forward=support_forward,
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- query -----


def query_read_status(
    process_query_key: str,
    target: Target | None = None,
    *,
    trace_id: str = "",
    env_id: str = "",
) -> QueryReadStatusIntent:
    """构造 query_read_status 意图."""
    return QueryReadStatusIntent(
        target=target,
        process_query_key=process_query_key,
        trace_id=trace_id,
        env_id=env_id,
    )


def query_ding_read_status(
    open_ding_id: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> QueryDingReadStatusIntent:
    """构造 query_ding_read_status 意图."""
    return QueryDingReadStatusIntent(
        target=target,
        open_ding_id=open_ding_id,
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- manage (recall/update/close/download) -----


def recall_message(
    message_id: str,
    *,
    msg_type: str = "sampleText",
    window: str | None = None,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> RecallMessageIntent:
    """构造 recall_message 意图."""
    return RecallMessageIntent(
        target=target,
        message_id=message_id,
        msg_type=msg_type,
        window=window,
        trace_id=trace_id,
        env_id=env_id,
    )


def update_card(
    card_instance_id: str,
    card_data: dict[str, Any],
    *,
    callback_route_key: str = "",
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> UpdateCardIntent:
    """构造 update_card 意图."""
    return UpdateCardIntent(
        target=target,
        card_instance_id=card_instance_id,
        card_data=card_data,
        callback_route_key=callback_route_key,
        trace_id=trace_id,
        env_id=env_id,
    )


def close_card(
    card_instance_id: str,
    *,
    callback_route_key: str = "",
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> CloseCardIntent:
    """构造 close_card 意图."""
    return CloseCardIntent(
        target=target,
        card_instance_id=card_instance_id,
        callback_route_key=callback_route_key,
        trace_id=trace_id,
        env_id=env_id,
    )


def download_file(
    message_id: str,
    *,
    save_path: str | None = None,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> DownloadFileIntent:
    """构造 download_file 意图."""
    return DownloadFileIntent(
        target=target,
        message_id=message_id,
        save_path=save_path,
        trace_id=trace_id,
        env_id=env_id,
    )


def recall_ding(
    ding_id: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> RecallDingIntent:
    """构造 recall_ding 意图."""
    return RecallDingIntent(
        target=target,
        ding_id=ding_id,
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- batch -----


def batch_send_oto(
    user_ids: list[str],
    msg_key: str,
    msg_param: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> BatchSendOTOIntent:
    """构造 batch_send_oto 意图."""
    return BatchSendOTOIntent(
        target=target,
        user_ids=user_ids,
        msg_key=msg_key,
        msg_param=msg_param,
        trace_id=trace_id,
        env_id=env_id,
    )


def batch_recall_group(
    open_conversation_id: str,
    process_query_keys: list[str],
    chatbot_id: str = "",
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> BatchRecallGroupIntent:
    """构造 batch_recall_group 意图."""
    return BatchRecallGroupIntent(
        target=target,
        open_conversation_id=open_conversation_id,
        process_query_keys=process_query_keys,
        chatbot_id=chatbot_id,
        trace_id=trace_id,
        env_id=env_id,
    )


def batch_recall_oto(
    process_query_keys: list[str],
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> BatchRecallOTOIntent:
    """构造 batch_recall_oto 意图."""
    return BatchRecallOTOIntent(
        target=target,
        process_query_keys=process_query_keys,
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- emotion -----


def reply_emotion(
    open_msg_id: str,
    open_conversation_id: str,
    emotion_type: str,
    *,
    emotion_name: str = "",
    text_emotion: dict[str, Any] | None = None,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> ReplyEmotionIntent:
    """构造 reply_emotion 意图."""
    return ReplyEmotionIntent(
        target=target,
        open_msg_id=open_msg_id,
        open_conversation_id=open_conversation_id,
        emotion_type=emotion_type,
        emotion_name=emotion_name,
        text_emotion=text_emotion or {},
        trace_id=trace_id,
        env_id=env_id,
    )


def recall_emotion(
    open_msg_id: str,
    open_conversation_id: str,
    emotion_type: str,
    *,
    emotion_name: str = "",
    text_emotion: dict[str, Any] | None = None,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> RecallEmotionIntent:
    """构造 recall_emotion 意图."""
    return RecallEmotionIntent(
        target=target,
        open_msg_id=open_msg_id,
        open_conversation_id=open_conversation_id,
        emotion_type=emotion_type,
        emotion_name=emotion_name,
        text_emotion=text_emotion or {},
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- ai_plugin -----


def execute_ai_skill(
    skill_id: str,
    input_data: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> ExecuteAiSkillIntent:
    """构造 execute_ai_skill 意图."""
    return ExecuteAiSkillIntent(
        target=target,
        skill_id=skill_id,
        input=input_data or {},
        context=context or {},
        trace_id=trace_id,
        env_id=env_id,
    )


def set_robot_plugin(
    plugin_info_list: list[dict[str, Any]],
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> SetRobotPluginIntent:
    """构造 set_robot_plugin 意图."""
    return SetRobotPluginIntent(
        target=target,
        plugin_info_list=plugin_info_list,
        trace_id=trace_id,
        env_id=env_id,
    )


def query_robot_plugin(
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> QueryRobotPluginIntent:
    """构造 query_robot_plugin 意图."""
    return QueryRobotPluginIntent(
        target=target,
        trace_id=trace_id,
        env_id=env_id,
    )


def clear_robot_plugin(
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> ClearRobotPluginIntent:
    """构造 clear_robot_plugin 意图."""
    return ClearRobotPluginIntent(
        target=target,
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- group -----


def add_robot_to_group(
    open_conversation_id: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> AddRobotToGroupIntent:
    """构造 add_robot_to_group 意图."""
    return AddRobotToGroupIntent(
        target=target,
        open_conversation_id=open_conversation_id,
        trace_id=trace_id,
        env_id=env_id,
    )


def get_bot_list_in_group(
    open_conversation_id: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> GetBotListInGroupIntent:
    """构造 get_bot_list_in_group 意图."""
    return GetBotListInGroupIntent(
        target=target,
        open_conversation_id=open_conversation_id,
        trace_id=trace_id,
        env_id=env_id,
    )


def query_bot_instance_in_group(
    *,
    page_number: int = 1,
    page_size: int = 20,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> QueryBotInstanceInGroupIntent:
    """构造 query_bot_instance_in_group 意图."""
    return QueryBotInstanceInGroupIntent(
        target=target,
        page_number=page_number,
        page_size=page_size,
        trace_id=trace_id,
        env_id=env_id,
    )


def manage_single_chat_status(
    status: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> ManageSingleChatStatusIntent:
    """构造 manage_single_chat_status 意图."""
    return ManageSingleChatStatusIntent(
        target=target,
        status=status,
        trace_id=trace_id,
        env_id=env_id,
    )


def send_ding_message(
    ding_template_id: str,
    receiver_user_id_list: list[str],
    *,
    open_conversation_id: str = "",
    content_params: dict[str, Any] | None = None,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> SendDingMessageIntent:
    """构造 send_ding_message 意图."""
    return SendDingMessageIntent(
        target=target,
        ding_template_id=ding_template_id,
        receiver_user_id_list=receiver_user_id_list,
        open_conversation_id=open_conversation_id,
        content_params=content_params or {},
        trace_id=trace_id,
        env_id=env_id,
    )


# ----- card_advanced -----


def streaming_update_card(
    out_track_id: str,
    content: str = "",
    *,
    guid: str = "",
    key: str = "",
    is_full: bool = False,
    is_finalize: bool = False,
    is_error: bool = False,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> StreamingUpdateCardIntent:
    """构造 streaming_update_card 意图."""
    return StreamingUpdateCardIntent(
        target=target,
        out_track_id=out_track_id,
        content=content,
        guid=guid,
        key=key,
        is_full=is_full,
        is_finalize=is_finalize,
        is_error=is_error,
        trace_id=trace_id,
        env_id=env_id,
    )


def register_card_callback(
    callback_url: str,
    callback_route_key: str,
    api_secret: str = "",
    *,
    force_update: bool = False,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> RegisterCardCallbackIntent:
    """构造 register_card_callback 意图."""
    return RegisterCardCallbackIntent(
        target=target,
        callback_url=callback_url,
        callback_route_key=callback_route_key,
        api_secret=api_secret,
        force_update=force_update,
        trace_id=trace_id,
        env_id=env_id,
    )


def create_and_deliver_card(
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
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> CreateAndDeliverCardIntent:
    """构造 create_and_deliver_card 意图."""
    return CreateAndDeliverCardIntent(
        target=target,
        card_template_id=card_template_id,
        card_data=card_data,
        user_id=user_id,
        out_track_id=out_track_id,
        open_space_id=open_space_id,
        callback_route_key=callback_route_key,
        callback_type=callback_type,
        im_robot_open_space_model=im_robot_open_space_model or {},
        im_group_open_space_model=im_group_open_space_model or {},
        trace_id=trace_id,
        env_id=env_id,
    )


def list_card_templates(
    template_ids: list[str] | None = None,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> ListCardTemplatesIntent:
    """构造 list_card_templates 意图."""
    return ListCardTemplatesIntent(
        target=target,
        template_ids=template_ids or [],
        trace_id=trace_id,
        env_id=env_id,
    )


def get_card_template(
    template_id: str,
    *,
    target: Target | None = None,
    trace_id: str = "",
    env_id: str = "",
) -> GetCardTemplateIntent:
    """构造 get_card_template 意图."""
    return GetCardTemplateIntent(
        target=target,
        template_id=template_id,
        trace_id=trace_id,
        env_id=env_id,
    )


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