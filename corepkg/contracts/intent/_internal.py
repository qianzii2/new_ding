# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""可变 payload Intent: AuditLog.

这些 Intent 的 payload 字段是动态的, 用 dict 存储.
TypedDict 无法声明未知字段, 因此用 ``UserDict[str, Any]`` 仅作为
类型提示, 实际存储仍是 msgspec 默认的 ``dict[str, Any]``.

.. note::
    ``RememberIntent`` 已在 v0.9 移除。该类从引入起就从未产生任何副作用
    (``apply_intents`` 仅计 ``succeeded=1``, 不写缓存), 属于误导性 API。
    若未来需要持久化缓存, 应通过 ``AuditLogIntent`` + EventBus 订阅方实现。
    ``RaiseCommandIntent`` 已在 v1.0 审计中移除（从未被生产代码使用）。
"""

from __future__ import annotations

from collections import UserDict
from typing import Any, Literal

import msgspec

from ._base import Intent


class AuditLogPayload(UserDict[str, Any]):
    """audit_log 意图的 payload 结构.

    使用 dict 而非 TypedDict, 因为 **fields 是动态的,
    TypedDict 无法声明未知字段.
    """


class AuditLogIntent(Intent, frozen=True, kw_only=True):
    """审计日志意图 (payload 可变字段多, 使用 dict 存储)."""

    kind: Literal["audit_log"] = "audit_log"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


__all__ = [
    "AuditLogIntent",
    "AuditLogPayload",
]