# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender + SendResult + 核心异常定义.

职责:
- ``Sender``: handler 内部调用 send.text/image/file 记录 Intent
- ``apply_intents``: 将 Intent 列表 fan-out 到 peer
- 类型/异常定义: ``SendResult``, ``DeliveryResult``, ``IntentExecutionError``
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    Intent,
    send_file,
    send_image,
    send_text,
    stamp_intent,
)
from corepkg.runtime.capabilities import has_capability
from corepkg.runtime.events import MessageDelivered
from corepkg.runtime.logging import get_logger
from corepkg.runtime.ports import (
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
)
from corepkg.runtime.resilience import (
    CircuitBreakerRegistry,
    CircuitOpenError,
    RetryConfig,
    with_retry,
)

DEFAULT_RETRY_CONFIG = RetryConfig()

if TYPE_CHECKING:
    from collections.abc import Sequence

    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.event import EventBus
    from corepkg.runtime.peer import PeerRegistry

logger = get_logger(__name__)


# ============================================================
# 异常定义
# ============================================================


class NotSupportedForErpError(TypeError):
    """ErpTarget 上调用了 Bot 专属方法(at / is_at_all)."""


class IntentExecutionError(RuntimeError):
    """单条 Intent 执行失败; 异常用于驱动重试与熔断."""


# ============================================================
# 类型定义
# ============================================================


@dataclass(frozen=True)
class DeliveryResult:
    """单条 Intent 的执行结果."""

    intent: Intent
    success: bool
    error: str | None = None


@dataclass(frozen=True)
class SendResult:
    """汇总一次 fan-out 的发送结果, 并保留逐 Intent 明细."""

    succeeded: int = 0
    failed: int = 0
    errors: dict[str, str] = field(default_factory=dict)
    deliveries: tuple[DeliveryResult, ...] = ()

    def merge(self, other: SendResult) -> SendResult:
        """合并另一个 SendResult."""
        merged_errors = dict(self.errors)
        merged_errors.update(other.errors)
        return SendResult(
            succeeded=self.succeeded + other.succeeded,
            failed=self.failed + other.failed,
            errors=merged_errors,
            deliveries=self.deliveries + other.deliveries,
        )


# ============================================================
# Sender
# ============================================================


class Sender:
    """Handler 内部调用 send.text/image/file 记录 Intent.

    实际发送由 App.dispatch 在 collect_intents 后调用 apply_intents 完成.
    """

    def __init__(
        self,
        *,
        handler_targets: Sequence[Target],
        env: Envelope,
        allow_echo: bool = False,
    ) -> None:
        self._env = env
        self._allow_echo = allow_echo
        self._targets = _resolve_targets(
            handler_targets=list(handler_targets),
            env=env,
            allow_echo=allow_echo,
        )
        self._recorded_intents: list[Intent] = []

    @property
    def targets(self) -> tuple[Target, ...]:
        """返回经过去重/echo 过滤后的目标列表."""
        return self._targets

    def intents(self) -> list[Intent]:
        """返回通过 send.* 调用累积的 Intent 列表."""
        return list(self._recorded_intents)

    def _record(self, intent: Intent) -> Intent:
        stamped: Intent = stamp_intent(  # type: ignore[assignment]
            intent,
            env_id=self._env.id,
            trace_id=self._env.trace_id,
        )
        self._recorded_intents.append(stamped)
        return stamped

    async def text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
    ) -> None:
        """记录一条文本发送 Intent."""
        if any(t.kind == "erp" for t in self._targets) and (at or is_at_all):
            msg = "at/is_at_all 仅支持 BotTarget, 不能在含 ErpTarget 时调用"
            raise NotSupportedForErpError(msg)
        for t in self._targets:
            self._record(send_text(content, target=t, at=at, is_at_all=is_at_all))
        return None

    async def image(self, path_or_url: str) -> None:
        """记录一条图片发送 Intent."""
        for t in self._targets:
            self._record(send_image(path_or_url, target=t))
        return None

    async def file(self, path: str) -> None:
        """记录一条文件发送 Intent."""
        for t in self._targets:
            self._record(send_file(path, target=t))
        return None


# ============================================================
# 内部工具
# ============================================================


def _resolve_targets(
    *,
    handler_targets: list[Target],
    env: Envelope,
    allow_echo: bool,
) -> tuple[Target, ...]:
    """合并 handler_targets U env.reply_to, 去重(按 kind+name), 过滤 echo."""
    by_key: dict[tuple[str, str], Target] = {}
    if env.reply_to is not None:
        rt = env.reply_to
        by_key[(rt.kind, rt.name)] = rt
    for t in handler_targets:
        key = (t.kind, t.name)
        if key in by_key:
            existing = by_key[key]
            merged_window = (
                existing.window if existing.window is not None else t.window
            )
            by_key[key] = Target(
                kind=existing.kind,
                name=existing.name,
                window=merged_window,
                message_type=existing.message_type,
            )
        else:
            by_key[key] = t
    out: list[Target] = []
    for t in by_key.values():
        if not allow_echo and env.source is not None and t.name == env.source.name:
            logger.debug("skip echo target | name=%s | kind=%s", t.name, t.kind)
            continue
        out.append(t)
    return tuple(out)


# ============================================================
# apply_intents (纯 Python fan-out)
# ============================================================


async def apply_intents(
    intents: Sequence[Intent],
    *,
    peers: PeerRegistry,
    default_targets: Sequence[Target] = (),
    circuit_breakers: CircuitBreakerRegistry | None = None,
    retry_config: RetryConfig | None = None,
    bus: EventBus | None = None,
) -> SendResult:
    """执行 Intent 列表, 合并所有 SendResult.

    Args:
        intents: 待执行的 Intent 序列.
        peers: 对端注册表.
        default_targets: Intent.target 为 None 时兜底目标序列.
        circuit_breakers: 每个 peer 的熔断器注册表.
        retry_config: 重试配置, 默认 3 次指数退避.
        bus: 可选 EventBus, 用于发布 MessageDelivered 事件.
    """
    if not intents:
        return SendResult()

    breakers = circuit_breakers or CircuitBreakerRegistry()
    cfg = retry_config or DEFAULT_RETRY_CONFIG

    # 按 target_name 分组
    groups: dict[str, tuple[str, list[Intent]]] = {}
    for intent in intents:
        # audit_log/raise_command 等非发送类 Intent 无需 target
        if intent.kind == "audit_log":
            continue
        name = intent.target.name if intent.target else (default_targets[0].name if default_targets else None)
        if name is None:
            logger.warning("Intent 无 target, 被跳过 | kind=%s", intent.kind)
            continue
        key = name
        if key not in groups:
            _, peer_intents = groups.setdefault(key, (name, []))
        else:
            _, peer_intents = groups[key]
        peer_intents.append(intent)

    merged = SendResult()

    for target_name, group_intents in groups.values():
        try:
            peer = peers.get(target_name)
        except KeyError as exc:
            error = str(exc)
            for idx in group_intents:
                delivery = DeliveryResult(intent=idx, success=False, error=error)
                merged = merged.merge(
                    SendResult(failed=1, errors={target_name: error}, deliveries=(delivery,)),
                )
                if bus is not None:
                    try:
                        bus.dispatch(MessageDelivered(
                            target_kind=idx.target.kind if idx.target else "unknown",
                            target_name=idx.target.name if idx.target else target_name,
                            intent_kind=idx.kind,
                            intent_id=idx.env_id,
                            success=False,
                            error=error,
                            trace_id=idx.trace_id,
                        ))
                    except Exception as exc2:
                        logger.warning("MessageDelivered 发布失败 | %s: %s", type(exc2).__name__, exc2)
            continue

        breaker = await breakers.get_or_create(target_name)

        for intent in group_intents:
            try:

                async def _do_send() -> Any:
                    return await _send_one(peer, intent)

                delivery = await with_retry(_do_send, config=cfg, circuit_breaker=breaker)
            except Exception as exc:
                if isinstance(exc, CircuitOpenError):
                    delivery = DeliveryResult(intent=intent, success=False, error="circuit_open")
                else:
                    delivery = DeliveryResult(
                        intent=intent, success=False, error=f"{type(exc).__name__}: {exc}"
                    )

            if delivery.success:
                merged = merged.merge(SendResult(succeeded=1, deliveries=(delivery,)))
            else:
                err = {target_name: delivery.error or "unknown"}
                merged = merged.merge(
                    SendResult(failed=1, errors=err, deliveries=(delivery,)),
                )
            # 发布 MessageDelivered 事件
            if bus is not None:
                try:
                    bus.dispatch(MessageDelivered(
                        target_kind=intent.target.kind if intent.target else "unknown",
                        target_name=intent.target.name if intent.target else target_name,
                        intent_kind=intent.kind,
                        intent_id=intent.env_id,
                        success=delivery.success,
                        error=delivery.error,
                        trace_id=intent.trace_id,
                    ))
                except Exception as exc:
                    logger.warning("MessageDelivered 发布失败 | %s: %s", type(exc).__name__, exc)

    return merged


async def _send_one(peer: Any, intent: Intent) -> DeliveryResult:
    """执行单条 Intent 发送 — dispatch table 路由."""
    handler = _INTENT_HANDLERS.get(intent.kind)
    if handler is None:
        return DeliveryResult(intent=intent, success=True)
    return await handler(peer, intent)


# ---- dispatch table ---------------------------------------------------------

def _cap_guard(capability: type) -> Any:
    """创建 capability 守卫: 检查 peer 是否支持该能力."""

    def check(peer: Any, intent: Intent) -> DeliveryResult | None:
        if not has_capability(peer, capability):
            return DeliveryResult(
                intent=intent, success=False,
                error=f"peer {getattr(peer, 'name', '?')} 不支持 {intent.kind} (缺少 {capability.__name__})",
            )
        return None

    return check


# 基础发送 — 无需 capability 检查
async def _handle_audit_log(peer: Any, intent: Intent) -> DeliveryResult:
    """审计日志 — 非发送类 Intent，由 AuditLogRaised 事件处理（当前未实现），此处为显式 no-op."""
    return DeliveryResult(intent=intent, success=True)

async def _handle_send_text(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.send_text(intent.text, at=intent.at, is_at_all=intent.is_at_all)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_send_image(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.send_image(intent.path_or_url)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_send_file(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.send_file(intent.path)
    return DeliveryResult(intent=intent, success=bool(ok))


# ---- 带 capability 守卫的 handler 工厂 ----

def _with_cap(capability: type, handler_fn: Any) -> Any:
    """装饰器: 先做 capability 检查再调用 handler."""
    guard = _cap_guard(capability)

    async def wrapped(peer: Any, intent: Intent) -> DeliveryResult:
        rejection = guard(peer, intent)
        if rejection is not None:
            return rejection
        return await handler_fn(peer, intent)

    return wrapped


# Ding 能力
async def _handle_send_ding(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.send_ding(intent.receivers, intent.content, remind_type=intent.remind_type, call_voice=intent.call_voice)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_recall_ding(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.recall_ding(intent.ding_id)
    return DeliveryResult(intent=intent, success=bool(ok))

# Card 能力
async def _handle_send_card(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.send_card(intent.template_id, intent.card_data, callback_type=intent.callback_type, callback_route_key=intent.callback_route_key, at_sender=intent.at_sender, at_all=intent.at_all, support_forward=intent.support_forward)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_update_card(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.update_card(intent.card_instance_id, intent.card_data, callback_route_key=intent.callback_route_key)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_close_card(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.close_card(intent.card_instance_id, callback_route_key=intent.callback_route_key)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_streaming_update_card(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.streaming_update_card(intent.out_track_id, intent.content, guid=intent.guid, key=intent.key, is_full=intent.is_full, is_finalize=intent.is_finalize, is_error=intent.is_error)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_register_card_callback(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.register_card_callback(intent.callback_url, intent.callback_route_key, intent.api_secret, force_update=intent.force_update)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_create_and_deliver_card(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.create_and_deliver_card(intent.card_template_id, intent.card_data, user_id=intent.user_id, out_track_id=intent.out_track_id, open_space_id=intent.open_space_id, callback_route_key=intent.callback_route_key, callback_type=intent.callback_type)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_list_card_templates(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.list_card_templates(intent.template_ids)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_get_card_template(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.get_card_template(intent.template_id)
    return DeliveryResult(intent=intent, success=result is not None)

# Query 能力
async def _handle_query_read_status(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.query_read_status(intent.process_query_key)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_query_ding_read_status(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.query_ding_read_status(intent.open_ding_id)
    return DeliveryResult(intent=intent, success=result is not None)

# Recall 能力
async def _handle_recall_message(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.recall_message(intent.message_id, msg_type=intent.msg_type)
    return DeliveryResult(intent=intent, success=bool(ok))

# Batch 能力
async def _handle_batch_send_oto(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.batch_send_oto(intent.user_ids, intent.msg_key, intent.msg_param)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_batch_recall_group(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.batch_recall_group(intent.open_conversation_id, intent.process_query_keys, intent.chatbot_id)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_batch_recall_oto(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.batch_recall_oto(intent.process_query_keys)
    return DeliveryResult(intent=intent, success=bool(ok))

# Emotion 能力
async def _handle_reply_emotion(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.reply_emotion(intent.open_msg_id, intent.open_conversation_id, intent.emotion_type, intent.emotion_name, intent.text_emotion)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_recall_emotion(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.recall_emotion(intent.open_msg_id, intent.open_conversation_id, intent.emotion_type, intent.emotion_name, intent.text_emotion)
    return DeliveryResult(intent=intent, success=bool(ok))

# AI 能力
async def _handle_execute_ai_skill(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.execute_ai_skill(intent.skill_id, intent.input, intent.context)
    return DeliveryResult(intent=intent, success=result is not None)

# Plugin 能力
async def _handle_set_robot_plugin(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.set_robot_plugin(intent.plugin_info_list)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_query_robot_plugin(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.query_robot_plugin()
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_clear_robot_plugin(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.clear_robot_plugin()
    return DeliveryResult(intent=intent, success=bool(ok))

# Group 能力
async def _handle_add_robot_to_group(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.add_robot_to_group(intent.open_conversation_id)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_get_bot_list_in_group(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.get_bot_list_in_group(intent.open_conversation_id)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_query_bot_instance_in_group(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.query_bot_instance_in_group(page_number=intent.page_number, page_size=intent.page_size)
    return DeliveryResult(intent=intent, success=result is not None)

async def _handle_manage_single_chat_status(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.manage_single_chat_status(intent.status)
    return DeliveryResult(intent=intent, success=bool(ok))

async def _handle_send_ding_message(peer: Any, intent: Intent) -> DeliveryResult:
    ok = await peer.send_ding_message(intent.ding_template_id, intent.receiver_user_id_list, open_conversation_id=intent.open_conversation_id, content_params=intent.content_params)
    return DeliveryResult(intent=intent, success=bool(ok))

# Download 能力
async def _handle_download_file(peer: Any, intent: Intent) -> DeliveryResult:
    result = await peer.download_file(intent.message_id, save_path=intent.save_path)
    return DeliveryResult(intent=intent, success=result is not None)


# ---- 构建 dispatch table ----

_INTENT_HANDLERS: dict[str, Any] = {
    # 非发送类 (无 capability 检查)
    "audit_log": _handle_audit_log,
    # 基础发送 (无 capability 检查)
    "send_text": _handle_send_text,
    "send_image": _handle_send_image,
    "send_file": _handle_send_file,
    # Ding 能力
    "send_ding": _with_cap(DingCapability, _handle_send_ding),
    "recall_ding": _with_cap(DingCapability, _handle_recall_ding),
    # Card 能力
    "send_card": _with_cap(CardCapability, _handle_send_card),
    "update_card": _with_cap(CardCapability, _handle_update_card),
    "close_card": _with_cap(CardCapability, _handle_close_card),
    "streaming_update_card": _with_cap(CardCapability, _handle_streaming_update_card),
    "register_card_callback": _with_cap(CardCapability, _handle_register_card_callback),
    "create_and_deliver_card": _with_cap(CardCapability, _handle_create_and_deliver_card),
    "list_card_templates": _with_cap(CardCapability, _handle_list_card_templates),
    "get_card_template": _with_cap(CardCapability, _handle_get_card_template),
    # Query 能力
    "query_read_status": _with_cap(QueryCapability, _handle_query_read_status),
    "query_ding_read_status": _with_cap(QueryCapability, _handle_query_ding_read_status),
    # Recall 能力
    "recall_message": _with_cap(RecallCapability, _handle_recall_message),
    # Batch 能力
    "batch_send_oto": _with_cap(BatchCapability, _handle_batch_send_oto),
    "batch_recall_group": _with_cap(BatchCapability, _handle_batch_recall_group),
    "batch_recall_oto": _with_cap(BatchCapability, _handle_batch_recall_oto),
    # Emotion 能力
    "reply_emotion": _with_cap(EmotionCapability, _handle_reply_emotion),
    "recall_emotion": _with_cap(EmotionCapability, _handle_recall_emotion),
    # AI 能力
    "execute_ai_skill": _with_cap(AICapability, _handle_execute_ai_skill),
    # Plugin 能力
    "set_robot_plugin": _with_cap(PluginCapability, _handle_set_robot_plugin),
    "query_robot_plugin": _with_cap(PluginCapability, _handle_query_robot_plugin),
    "clear_robot_plugin": _with_cap(PluginCapability, _handle_clear_robot_plugin),
    # Group 能力
    "add_robot_to_group": _with_cap(GroupCapability, _handle_add_robot_to_group),
    "get_bot_list_in_group": _with_cap(GroupCapability, _handle_get_bot_list_in_group),
    "query_bot_instance_in_group": _with_cap(GroupCapability, _handle_query_bot_instance_in_group),
    "manage_single_chat_status": _with_cap(GroupCapability, _handle_manage_single_chat_status),
    "send_ding_message": _with_cap(GroupCapability, _handle_send_ding_message),
    # Download 能力
    "download_file": _with_cap(DownloadCapability, _handle_download_file),
}


__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "DeliveryResult",
    "IntentExecutionError",
    "NotSupportedForErpError",
    "SendResult",
    "Sender",
    "apply_intents",
]