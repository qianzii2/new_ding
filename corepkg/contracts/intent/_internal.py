# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""可变 payload Intent: AuditLog / Remember / RaiseCommand.

这些 Intent 的 payload 字段是动态的, 用 dict 存储.
TypedDict 无法声明未知字段, 因此用 ``UserDict[str, Any]`` 仅作为
类型提示, 实际存储仍是 msgspec 默认的 ``dict[str, Any]``.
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


class RememberPayload(UserDict[str, Any]):
    """remember 意图的 payload 结构."""


class RaiseCommandPayload(UserDict[str, Any]):
    """raise_command 意图的 payload 结构."""


class AuditLogIntent(Intent, frozen=True, kw_only=True):
    """审计日志意图 (payload 可变字段多, 使用 dict 存储)."""

    kind: Literal["audit_log"] = "audit_log"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


class RememberIntent(Intent, frozen=True, kw_only=True):
    """记忆/缓存意图 (payload 字段相对固定但 value 类型可变).

    注意: 当前是"非发送类"占位 Intent -- ``sender.apply_intents`` 只对其计
    ``succeeded=1``, 没有任何缓存写入副作用. 历史 docstring 声称"写到缓存"
    与实际行为不符, 属误导 (曾多次误导读者以为 remember 已落地). 若未来
    需要真正持久化, 应仿照 ``AuditLogIntent`` 发布事件 (如 ``RememberRaised``)
    由订阅方落盘, 或在 ``apply_intents`` 注入 Cache 后端; 在此之前不要把
    remember 当作"已实现的缓存写入".

    TODO: 要么实现缓存写入副作用 (通过 EventBus 发布 RememberRaised 事件),
    要么在下一主版本中移除 RememberIntent 及相关工厂函数 remember().
    """

    kind: Literal["remember"] = "remember"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


class RaiseCommandIntent(Intent, frozen=True, kw_only=True):
    """命令触发意图 (payload 传递任意命令结构)."""

    kind: Literal["raise_command"] = "raise_command"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


__all__ = [
    "AuditLogIntent",
    "AuditLogPayload",
    "RaiseCommandIntent",
    "RaiseCommandPayload",
    "RememberIntent",
    "RememberPayload",
]