# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent handler 注册表.

B.3 重构: 按 capability 分组定义 25 个 ``_do_xxx`` handler,
每个需要特定 Capability 的 handler 开头加 has_capability() 检查,
缺失则直接返回 False (失败而非 NotImplemented).

# --------------------------------------------------------------------------
# 设计意图 (2026-08 加注, 防止后续被误判为"可压缩/可反射")
# --------------------------------------------------------------------------
#
# 状态: **25 个显式 _do_xxx 助手是有意识的设计, 不是历史冗余**.
#
# 候选方案确实存在:
#   - 反射: ``getattr(peer, "send_" + intent.kind, None)``
#   - ``__init_subclass__`` 自动注册
#
# 都没采用, 原因 (B.5 重构时反复讨论后定稿):
#   1. 25 种 Intent 字段差异很大 (SendTextIntent 只有 text+at,
#      SendCardIntent 有 template_id + card_data + 5 个 kwargs).
#      反射会丢 IDE 补全 / type check; 任何 Intent class 改了字段, 都
#      必须显式改 25 处 _do_xxx, 这点 "反向耦合" 是优点而非缺点.
#   2. B.5 引入 ``_has_capability`` helper 后, 25 个函数的形式已经高度
#      一致 (capability 检查 + maybe_await + 字段映射), 维护成本由
#      helper 收敛, 而不是 ``if capability.has_attr`` 反射兜底.
#   3. ``_intent_registry.register`` 用 ``functools.singledispatch`` 在
#      Python 3.12 异步场景不可用, 现有手动 registry 是无 Python 退化
#      方案, 不依赖 ``@singledispatch``.
#
# 后续如果项目决定走反射:
#   - 必须先把所有 SendTextIntent 等改成 ``dataclass(fields_as_dict)``,
#     这样反射才能拿到字段;
#   - 并且给每个能力补 ``has_capability(peer, attr_name)`` 反射版.
# 上面的 work 量与 B.5 重构等同, 但失去 type safety, 实际不合算.
#
# 结论: 注释保留, **不要"为简化而反射化"**. 请保留 25 个 _do_xxx.
# --------------------------------------------------------------------------
"""

from __future__ import annotations

from typing import Any

from corepkg._utils import maybe_await
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    AddRobotToGroupIntent,
    BatchRecallGroupIntent,
    BatchRecallOTOIntent,
    BatchSendOTOIntent,
    ClearRobotPluginIntent,
    CloseCardIntent,
    CreateAndDeliverCardIntent,
    DownloadFileIntent,
    ExecuteAiSkillIntent,
    GetBotListInGroupIntent,
    GetCardTemplateIntent,
    ListCardTemplatesIntent,
    ManageSingleChatStatusIntent,
    QueryBotInstanceInGroupIntent,
    QueryDingReadStatusIntent,
    QueryReadStatusIntent,
    QueryRobotPluginIntent,
    RecallDingIntent,
    RecallEmotionIntent,
    RecallMessageIntent,
    RegisterCardCallbackIntent,
    ReplyEmotionIntent,
    SendCardIntent,
    SendDingIntent,
    SendDingMessageIntent,
    SendFileIntent,
    SendImageIntent,
    SendTextIntent,
    SetRobotPluginIntent,
    StreamingUpdateCardIntent,
    UpdateCardIntent,
)
from corepkg.runtime.capabilities import (
    AICapability,
    BatchCapability,
    CardCapability,
    DingCapability,
    DownloadCapability,
    EmotionCapability,
    GroupCapability,
    PluginCapability,
    QueryCapability,
    RecallCapability,
    has_capability,
)
from corepkg.runtime.logging import get_logger

from ._intent_registry import register

logger = get_logger(__name__)


def _kind_specific_kwargs(target: Target | None) -> dict[str, Any]:
    """根据 target.kind 拼出仅传 peer 支持的 kwargs."""
    if target is None:
        return {}
    if target.kind == "bot" and target.window is not None:
        return {"window": target.window}
    if target.kind == "erp" and target.message_type is not None:
        return {"message_type": target.message_type}
    return {}


def _has_capability(peer: Any, capability: type, intent: Any) -> bool:
    """检查 peer 是否具备 capability; 缺失时打 warning 并返回 False.

    早期各个 _do_xxx handler 各自重复 5 行 capability 检查 + warning 模板,
    散落在 25 个函数里. B.5 后统一走本 helper:
    - 行为不变 (warning message 仅 capability name 改为 ``capability.__name__``,
      从硬编码字符串改为 Reflect, 后续新增 Capability Protocol 时无需同步改 log 文案);
    - 缺失值 (False / None) 由调用方决定, helper 不参与, 避免下沉协议语义.

    Args:
        peer: Peer 实例.
        capability: Capability Protocol 类型 (如 DingCapability).
        intent: 当前 Intent, 用于 log 的 intent.kind.

    Returns:
        bool: True 表示 capability 存在, False 表示缺失 (调用方应返回缺失值).
    """
    if has_capability(peer, capability):
        return True
    logger.warning(
        "peer 不支持 %s | peer=%s | intent=%s",
        capability.__name__,
        getattr(peer, "name", "?"),
        intent.kind,
    )
    return False


# ---------------------------------------------------------------------------
# 基础发送 (text/image/file) - 无需 capability 检查
# ---------------------------------------------------------------------------

async def _do_send_text(
    peer: Any,
    intent: SendTextIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 send_text Intent."""
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(
        peer.send_text(intent.text, at=intent.at, is_at_all=intent.is_at_all, **kwargs),
    )


async def _do_send_image(
    peer: Any,
    intent: SendImageIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 send_image Intent."""
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(peer.send_image(intent.path_or_url, **kwargs))


async def _do_send_file(
    peer: Any,
    intent: SendFileIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 send_file Intent."""
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(peer.send_file(intent.path, **kwargs))


# ---------------------------------------------------------------------------
# DingCapability
# ---------------------------------------------------------------------------

async def _do_send_ding(
    peer: Any,
    intent: SendDingIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 send_ding Intent."""
    if not _has_capability(peer, DingCapability, intent):
        return False
    return await maybe_await(
        peer.send_ding(
            intent.receivers,
            intent.content,
            remind_type=intent.remind_type,
            call_voice=intent.call_voice,
        ),
    )


async def _do_send_card(
    peer: Any,
    intent: SendCardIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 send_card Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return False
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(
        peer.send_card(
            intent.template_id,
            intent.card_data,
            callback_type=intent.callback_type,
            callback_route_key=intent.callback_route_key,
            at_sender=intent.at_sender,
            at_all=intent.at_all,
            support_forward=intent.support_forward,
            **kwargs,
        ),
    )


# ---------------------------------------------------------------------------
# QueryCapability
# ---------------------------------------------------------------------------

async def _do_query_read_status(
    peer: Any,
    intent: QueryReadStatusIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 query_read_status Intent."""
    if not _has_capability(peer, QueryCapability, intent):
        return None
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(peer.query_read_status(intent.process_query_key, **kwargs))


# ---------------------------------------------------------------------------
# RecallCapability
# ---------------------------------------------------------------------------

async def _do_recall_message(
    peer: Any,
    intent: RecallMessageIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 recall_message Intent."""
    if not _has_capability(peer, RecallCapability, intent):
        return False
    kwargs = _kind_specific_kwargs(target)
    return await maybe_await(
        peer.recall_message(intent.message_id, msg_type=intent.msg_type, **kwargs),
    )


# ---------------------------------------------------------------------------
# CardCapability
# ---------------------------------------------------------------------------

async def _do_update_card(
    peer: Any,
    intent: UpdateCardIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 update_card Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return False
    return await maybe_await(
        peer.update_card(intent.card_instance_id, intent.card_data, callback_route_key=intent.callback_route_key),
    )


async def _do_close_card(
    peer: Any,
    intent: CloseCardIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 close_card Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return False
    return await maybe_await(
        peer.close_card(intent.card_instance_id, callback_route_key=intent.callback_route_key),
    )


# ---------------------------------------------------------------------------
# DownloadCapability
# ---------------------------------------------------------------------------

async def _do_download_file(
    peer: Any,
    intent: DownloadFileIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 download_file Intent."""
    if not _has_capability(peer, DownloadCapability, intent):
        return None
    return await maybe_await(peer.download_file(intent.message_id, save_path=intent.save_path))


# ---------------------------------------------------------------------------
# RecallCapability - Ding
# ---------------------------------------------------------------------------

async def _do_recall_ding(
    peer: Any,
    intent: RecallDingIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 recall_ding Intent."""
    if not _has_capability(peer, DingCapability, intent):
        return False
    return await maybe_await(peer.recall_ding(intent.ding_id))


# ---------------------------------------------------------------------------
# BatchCapability
# ---------------------------------------------------------------------------

async def _do_batch_send_oto(
    peer: Any,
    intent: BatchSendOTOIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 batch_send_oto Intent."""
    if not _has_capability(peer, BatchCapability, intent):
        return False
    return await maybe_await(
        peer.batch_send_oto(user_ids=intent.user_ids, msg_key=intent.msg_key, msg_param=intent.msg_param),
    )


async def _do_batch_recall_group(
    peer: Any,
    intent: BatchRecallGroupIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 batch_recall_group Intent."""
    if not _has_capability(peer, BatchCapability, intent):
        return False
    return await maybe_await(
        peer.batch_recall_group(
            open_conversation_id=intent.open_conversation_id,
            process_query_keys=intent.process_query_keys,
            chatbot_id=intent.chatbot_id,
        ),
    )


async def _do_batch_recall_oto(
    peer: Any,
    intent: BatchRecallOTOIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 batch_recall_oto Intent."""
    if not _has_capability(peer, BatchCapability, intent):
        return False
    return await maybe_await(peer.batch_recall_oto(intent.process_query_keys))


# ---------------------------------------------------------------------------
# EmotionCapability
# ---------------------------------------------------------------------------

async def _do_reply_emotion(
    peer: Any,
    intent: ReplyEmotionIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 reply_emotion Intent."""
    if not _has_capability(peer, EmotionCapability, intent):
        return False
    return await maybe_await(
        peer.reply_emotion(
            open_msg_id=intent.open_msg_id,
            open_conversation_id=intent.open_conversation_id,
            emotion_type=intent.emotion_type,
            emotion_name=intent.emotion_name,
            text_emotion=intent.text_emotion,
        ),
    )


async def _do_recall_emotion(
    peer: Any,
    intent: RecallEmotionIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 recall_emotion Intent."""
    if not _has_capability(peer, EmotionCapability, intent):
        return False
    return await maybe_await(
        peer.recall_emotion(
            open_msg_id=intent.open_msg_id,
            open_conversation_id=intent.open_conversation_id,
            emotion_type=intent.emotion_type,
            emotion_name=intent.emotion_name,
            text_emotion=intent.text_emotion,
        ),
    )


# ---------------------------------------------------------------------------
# AICapability
# ---------------------------------------------------------------------------

async def _do_execute_ai_skill(
    peer: Any,
    intent: ExecuteAiSkillIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 execute_ai_skill Intent."""
    if not _has_capability(peer, AICapability, intent):
        return None
    return await maybe_await(
        peer.execute_ai_skill(skill_id=intent.skill_id, input_data=intent.input, context=intent.context),
    )


# ---------------------------------------------------------------------------
# PluginCapability
# ---------------------------------------------------------------------------

async def _do_set_robot_plugin(
    peer: Any,
    intent: SetRobotPluginIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 set_robot_plugin Intent."""
    if not _has_capability(peer, PluginCapability, intent):
        return False
    return await maybe_await(peer.set_robot_plugin(intent.plugin_info_list))


async def _do_query_robot_plugin(
    peer: Any,
    intent: QueryRobotPluginIntent | None = None,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 query_robot_plugin Intent."""
    if not _has_capability(peer, PluginCapability, intent):
        return None
    return await maybe_await(peer.query_robot_plugin())


async def _do_clear_robot_plugin(
    peer: Any,
    intent: ClearRobotPluginIntent | None = None,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 clear_robot_plugin Intent."""
    if not _has_capability(peer, PluginCapability, intent):
        return False
    return await maybe_await(peer.clear_robot_plugin())


# ---------------------------------------------------------------------------
# GroupCapability / DingMessage / DingReadStatus
# ---------------------------------------------------------------------------

async def _do_add_robot_to_group(
    peer: Any,
    intent: AddRobotToGroupIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 add_robot_to_group Intent."""
    if not _has_capability(peer, GroupCapability, intent):
        return False
    return await maybe_await(peer.add_robot_to_group(intent.open_conversation_id))


async def _do_get_bot_list_in_group(
    peer: Any,
    intent: GetBotListInGroupIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 get_bot_list_in_group Intent."""
    if not _has_capability(peer, GroupCapability, intent):
        return None
    return await maybe_await(peer.get_bot_list_in_group(intent.open_conversation_id))


async def _do_query_bot_instance_in_group(
    peer: Any,
    intent: QueryBotInstanceInGroupIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 query_bot_instance_in_group Intent."""
    if not _has_capability(peer, GroupCapability, intent):
        return None
    return await maybe_await(
        peer.query_bot_instance_in_group(page_number=intent.page_number, page_size=intent.page_size),
    )


async def _do_manage_single_chat_status(
    peer: Any,
    intent: ManageSingleChatStatusIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 manage_single_chat_status Intent."""
    if not _has_capability(peer, GroupCapability, intent):
        return False
    return await maybe_await(peer.manage_single_chat_status(intent.status))


async def _do_send_ding_message(
    peer: Any,
    intent: SendDingMessageIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 send_ding_message Intent."""
    if not _has_capability(peer, GroupCapability, intent):
        return False
    return await maybe_await(
        peer.send_ding_message(
            ding_template_id=intent.ding_template_id,
            receiver_user_id_list=intent.receiver_user_id_list,
            open_conversation_id=intent.open_conversation_id,
            content_params=intent.content_params,
        ),
    )


async def _do_query_ding_read_status(
    peer: Any,
    intent: QueryDingReadStatusIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 query_ding_read_status Intent."""
    if not _has_capability(peer, QueryCapability, intent):
        return None
    return await maybe_await(peer.query_ding_read_status(intent.open_ding_id))


# ---------------------------------------------------------------------------
# CardCapability - Advanced
# ---------------------------------------------------------------------------

async def _do_streaming_update_card(
    peer: Any,
    intent: StreamingUpdateCardIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 streaming_update_card Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return False
    return await maybe_await(
        peer.streaming_update_card(
            out_track_id=intent.out_track_id,
            content=intent.content,
            guid=intent.guid,
            key=intent.key,
            is_full=intent.is_full,
            is_finalize=intent.is_finalize,
            is_error=intent.is_error,
        ),
    )


async def _do_register_card_callback(
    peer: Any,
    intent: RegisterCardCallbackIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 register_card_callback Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return False
    return await maybe_await(
        peer.register_card_callback(
            callback_url=intent.callback_url,
            callback_route_key=intent.callback_route_key,
            api_secret=intent.api_secret,
            force_update=intent.force_update,
        ),
    )


async def _do_create_and_deliver_card(
    peer: Any,
    intent: CreateAndDeliverCardIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 create_and_deliver_card Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return None
    return await maybe_await(
        peer.create_and_deliver_card(
            card_template_id=intent.card_template_id,
            card_data=intent.card_data,
            user_id=intent.user_id,
            out_track_id=intent.out_track_id,
            open_space_id=intent.open_space_id,
            callback_route_key=intent.callback_route_key,
            callback_type=intent.callback_type,
            im_robot_open_space_model=intent.im_robot_open_space_model,
            im_group_open_space_model=intent.im_group_open_space_model,
        ),
    )


async def _do_list_card_templates(
    peer: Any,
    intent: ListCardTemplatesIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 list_card_templates Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return None
    return await maybe_await(peer.list_card_templates(intent.template_ids))


async def _do_get_card_template(
    peer: Any,
    intent: GetCardTemplateIntent,
    target: Target | None = None,
    **extra: Any,
) -> Any:
    """调度 get_card_template Intent."""
    if not _has_capability(peer, CardCapability, intent):
        return None
    return await maybe_await(peer.get_card_template(intent.template_id))


# ---------------------------------------------------------------------------
# 注册到分发表 (模块加载时执行)
# ---------------------------------------------------------------------------

register(SendTextIntent)(_do_send_text)
register(SendImageIntent)(_do_send_image)
register(SendFileIntent)(_do_send_file)
register(SendDingIntent)(_do_send_ding)
register(SendCardIntent)(_do_send_card)
register(QueryReadStatusIntent)(_do_query_read_status)
register(RecallMessageIntent)(_do_recall_message)
register(UpdateCardIntent)(_do_update_card)
register(CloseCardIntent)(_do_close_card)
register(DownloadFileIntent)(_do_download_file)
register(RecallDingIntent)(_do_recall_ding)
register(BatchSendOTOIntent)(_do_batch_send_oto)
register(BatchRecallGroupIntent)(_do_batch_recall_group)
register(BatchRecallOTOIntent)(_do_batch_recall_oto)
register(ReplyEmotionIntent)(_do_reply_emotion)
register(RecallEmotionIntent)(_do_recall_emotion)
register(ExecuteAiSkillIntent)(_do_execute_ai_skill)
register(SetRobotPluginIntent)(_do_set_robot_plugin)
register(QueryRobotPluginIntent)(_do_query_robot_plugin)
register(ClearRobotPluginIntent)(_do_clear_robot_plugin)
register(AddRobotToGroupIntent)(_do_add_robot_to_group)
register(GetBotListInGroupIntent)(_do_get_bot_list_in_group)
register(QueryBotInstanceInGroupIntent)(_do_query_bot_instance_in_group)
register(ManageSingleChatStatusIntent)(_do_manage_single_chat_status)
register(SendDingMessageIntent)(_do_send_ding_message)
register(QueryDingReadStatusIntent)(_do_query_ding_read_status)
register(StreamingUpdateCardIntent)(_do_streaming_update_card)
register(RegisterCardCallbackIntent)(_do_register_card_callback)
register(CreateAndDeliverCardIntent)(_do_create_and_deliver_card)
register(ListCardTemplatesIntent)(_do_list_card_templates)
register(GetCardTemplateIntent)(_do_get_card_template)

__all__ = [
    "_do_add_robot_to_group",
    "_do_batch_recall_group",
    "_do_batch_recall_oto",
    "_do_batch_send_oto",
    "_do_clear_robot_plugin",
    "_do_close_card",
    "_do_create_and_deliver_card",
    "_do_download_file",
    "_do_execute_ai_skill",
    "_do_get_bot_list_in_group",
    "_do_get_card_template",
    "_do_list_card_templates",
    "_do_manage_single_chat_status",
    "_do_query_bot_instance_in_group",
    "_do_query_ding_read_status",
    "_do_query_read_status",
    "_do_query_robot_plugin",
    "_do_recall_ding",
    "_do_recall_emotion",
    "_do_recall_message",
    "_do_register_card_callback",
    "_do_reply_emotion",
    "_do_send_card",
    "_do_send_ding",
    "_do_send_ding_message",
    "_do_send_file",
    "_do_send_image",
    "_do_send_text",
    "_do_set_robot_plugin",
    "_do_streaming_update_card",
    "_do_update_card",
    "_kind_specific_kwargs",
]
