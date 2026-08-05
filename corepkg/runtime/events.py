# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""事件类型 -- HandlerFailed / IntentRaised / MessageDelivered..

放在 runtime 层而非 app 层:
- matching.py / HandlerGroup 需要发布 HandlerFailed
- 如果放在 app 层会造成 corepkg -> app 的反向依赖
- 所以事件类声明在 runtime,app 层只做 re-export
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import msgspec

if TYPE_CHECKING:
    from corepkg.contracts.intent import Intent


class HandlerFailed(msgspec.Struct, frozen=True, kw_only=True):
    """handler 抛异常时发布的事件.."""

    handler_name: str
    error: str
    trace_id: str = ""


class IntentRaised(msgspec.Struct, frozen=True, kw_only=True):
    """每个 Intent 派发前发布.."""

    # 使用字符串形式 "Intent" 避免运行时循环导入
    intent: Intent  # type: ignore[valid-type]
    trace_id: str = ""


class AuditLogRaised(msgspec.Struct, frozen=True, kw_only=True):
    """audit_log Intent 派发时发布.

    订阅方按需落盘/转发,核心 runtime 不负责任何 sink.
    默认订阅方在 ``adapters/audit/file_sink.py`` 提供 (JSONL 文件落盘).
    若无订阅方, sender 仍计 succeeded=1 (与历史行为一致), 但事件
    会被 EventBus 静默丢弃 — 应在 App 启动时检查 ``bus.subscriber_count(AuditLogRaised)``
    决定是否需要告警.
    """

    action: str
    payload: dict[str, Any]
    env_id: str = ""
    trace_id: str = ""
    timestamp: float = 0.0  # time.time() 浮点秒,便于排序/截断


class MessageDelivered(msgspec.Struct, frozen=True, kw_only=True):
    """消息实际发送后发布.."""

    target_kind: str
    target_name: str
    intent_kind: str
    intent_id: str
    success: bool
    error: str | None = None
    trace_id: str = ""


# ============================================================
# 健康检查事件
# ============================================================


class PeerHealthChanged(msgspec.Struct, frozen=True, kw_only=True):
    """对端健康状态变更时发布..

    用于告警,监控等.
    """

    peer_name: str
    peer_host: str
    old_status: str  # HealthStatus value (StrEnum, value == name)
    new_status: str  # HealthStatus value (StrEnum, value == name)
    phi: float


class PeerDied(msgspec.Struct, frozen=True, kw_only=True):
    """对端节点死亡时发布..

    发生在执行重启命令之前.
    """

    peer_name: str
    peer_host: str
    restart_command: str
    phi: float


class PeerRestarted(msgspec.Struct, frozen=True, kw_only=True):
    """对端节点重启成功时发布.."""

    peer_name: str
    success: bool
    message: str


__all__ = [
    "AuditLogRaised",
    "HandlerFailed",
    "IntentRaised",
    "MessageDelivered",
    "PeerDied",
    "PeerHealthChanged",
    "PeerRestarted",
]
