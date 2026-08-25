# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""事件类型 -- HandlerFailed / IntentRaised / MessageDelivered.

放在 runtime 层而非 app 层:
- matching.py / HandlerGroup 需要发布 HandlerFailed
- 如果放在 app 层会造成 corepkg -> app 的反向依赖
- 所以事件类声明在 runtime, app 层只做 re-export
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import msgspec

if TYPE_CHECKING:
    from corepkg.contracts.intent import Intent


class HandlerFailed(msgspec.Struct, frozen=True, kw_only=True):
    """handler 抛异常时发布的事件."""

    handler_name: str
    error: str
    trace_id: str = ""


class IntentRaised(msgspec.Struct, frozen=True, kw_only=True):
    """每个 Intent 派发前发布."""

    intent: Intent  # type: ignore[valid-type]
    trace_id: str = ""


class AuditLogRaised(msgspec.Struct, frozen=True, kw_only=True):
    """audit_log Intent 派发时发布."""

    action: str
    payload: dict[str, Any]
    env_id: str = ""
    trace_id: str = ""
    timestamp: float = 0.0


class MessageDelivered(msgspec.Struct, frozen=True, kw_only=True):
    """消息实际发送后发布."""

    target_kind: str
    target_name: str
    intent_kind: str
    intent_id: str
    success: bool
    error: str | None = None
    trace_id: str = ""


__all__ = [
    "AuditLogRaised",
    "HandlerFailed",
    "IntentRaised",
    "MessageDelivered",
]