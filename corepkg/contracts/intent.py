# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent - handler 声明"想做什么", 不直接调用发钉钉 SDK.

设计要点:
- Intent 是声明式的, App 层 fan-out 时才真正执行.
- Intent 与 handler 返回值兼容: handler 可返回 Intent 列表, 也可继续用 send.*.
- Event 是 bus 在组件之间流转的, 与 Intent 不同.

Intent 类型安全设计:
- SendTextIntent/SendImageIntent/SendFileIntent: 具体字段 (完全类型安全)
- AuditLogIntent/RememberIntent/RaiseCommandIntent: payload 用 dict[str, Any]
- 工厂函数是推荐入口; 直接构造各 Intent 子类用于测试/特殊场景.
"""

from __future__ import annotations

from collections import UserDict
from typing import Any, Literal

import msgspec

from . import envelope as _envelope

Target = _envelope.Target

IntentKind = Literal[
    "send_text",
    "send_image",
    "send_file",
    "audit_log",
    "remember",
    "raise_command",
]


# ---------------------------------------------------------------------------
# 可变负载意图的 TypedDict
# ---------------------------------------------------------------------------


class AuditLogPayload(UserDict[str, Any]):
    """audit_log 意图的 payload 结构.

    使用 dict 而非 TypedDict, 因为 **fields 是动态的,
    TypedDict 无法声明未知字段.
    """


class RememberPayload(UserDict[str, Any]):
    """remember 意图的 payload 结构."""


class RaiseCommandPayload(UserDict[str, Any]):
    """raise_command 意图的 payload 结构."""


# ---------------------------------------------------------------------------
# Intent 基类(仅包含共享字段)
# ---------------------------------------------------------------------------


class Intent(msgspec.Struct, frozen=True, kw_only=True):
    """声明式的"用户意图" - 由 App 层统一 fan-out 到 peer.

    Attributes:
        kind: intent 类型.
        target: 涉及发送时的目标; None 表示非发送类 (审计/记忆/命令).
        trace_id: 透传 trace_id.
        env_id: envelope.id 透传, 供幂等去重.

    子类 (send_*): 使用具体字段, 类型安全.
    子类 (audit_log/remember/raise_command): 使用 payload dict, 字段在 TypedDict 中定义.
    """

    kind: IntentKind
    target: Target | None = None
    trace_id: str = ""
    env_id: str = ""


class SendTextIntent(Intent, frozen=True, kw_only=True):
    """发送文本消息意图 (类型安全)."""

    kind: Literal["send_text"] = "send_text"  # type: ignore[assignment]
    text: str = ""
    at: list[str] | None = None
    is_at_all: bool = False


class SendImageIntent(Intent, frozen=True, kw_only=True):
    """发送图片消息意图 (类型安全)."""

    kind: Literal["send_image"] = "send_image"  # type: ignore[assignment]
    path_or_url: str = ""


class SendFileIntent(Intent, frozen=True, kw_only=True):
    """发送文件消息意图 (类型安全)."""

    kind: Literal["send_file"] = "send_file"  # type: ignore[assignment]
    path: str = ""


# ---------------------------------------------------------------------------
# TypedDict 风格的变长负载意图
# ---------------------------------------------------------------------------


class AuditLogIntent(Intent, frozen=True, kw_only=True):
    """审计日志意图 (payload 可变字段多, 使用 dict 存储)."""

    kind: Literal["audit_log"] = "audit_log"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


class RememberIntent(Intent, frozen=True, kw_only=True):
    """记忆/缓存意图 (payload 字段相对固定但 value 类型可变)."""

    kind: Literal["remember"] = "remember"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


class RaiseCommandIntent(Intent, frozen=True, kw_only=True):
    """命令触发意图 (payload 传递任意命令结构)."""

    kind: Literal["raise_command"] = "raise_command"  # type: ignore[assignment]
    payload: dict[str, Any] = msgspec.field(default_factory=dict)


# ---------------------------------------------------------------------------
# 所有意图的类型别名
# ---------------------------------------------------------------------------

# 联合类型: sender.py 的 match/case 和类型检查器都需要
AnyIntent = (
    SendTextIntent
    | SendImageIntent
    | SendFileIntent
    | AuditLogIntent
    | RememberIntent
    | RaiseCommandIntent
)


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

    是 :func:`corepkg.runtime.matching.HandlerGroup._stamp` 与
    :func:`app._container._stamp_intent` 共同依赖的真实实现; 历史上两处各自实现且注释互相
    引用, 现在合并到 ``corepkg.contracts.intent.stamp_intent`` 一处, 行为对齐 + 减少重复.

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


def send_text(
    text: str,
    target: Target | None = None,
    *,
    at: list[str] | None = None,
    is_at_all: bool = False,
    trace_id: str = "",
    env_id: str = "",
) -> SendTextIntent:
    """构造 send_text 意图 (类型安全).

    Args:
        text: 要发送的文本内容.
        target: 发送目标 (user_id 或 staff_id).
        at: 需要 @ 的用户列表.
        is_at_all: 是否 @所有人.
        trace_id: trace ID.
        env_id: envelope ID.

    Returns:
        SendTextIntent: 类型安全的发送文本意图.
    """
    return SendTextIntent(
        target=target,
        text=text,
        at=at,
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
    """构造 send_image 意图 (类型安全).

    Args:
        path_or_url: 图片路径或 URL.
        target: 发送目标 (user_id 或 staff_id).
        trace_id: trace ID.
        env_id: envelope ID.

    Returns:
        SendImageIntent: 类型安全的发送图片意图.
    """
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
    """构造 send_file 意图 (类型安全).

    Args:
        path: 文件路径.
        target: 发送目标 (user_id 或 staff_id).
        trace_id: trace ID.
        env_id: envelope ID.

    Returns:
        SendFileIntent: 类型安全的发送文件意图.
    """
    return SendFileIntent(
        target=target,
        path=path,
        trace_id=trace_id,
        env_id=env_id,
    )


def audit_log(
    action: str,
    *,
    trace_id: str = "",
    env_id: str = "",
    **fields: Any,
) -> AuditLogIntent:
    """构造 audit_log 意图.

    Args:
        action: 审计动作名.
        trace_id: trace ID.
        env_id: envelope ID.
        **fields: 审计附加字段 (如 order_id, user_id 等).

    Returns:
        AuditLogIntent: 审计日志意图.
    """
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
    """构造 remember 意图 (写到缓存).

    Args:
        key: 缓存键名.
        value: 要缓存的值.
        ttl: 过期时间(秒), None 表示永不过期.
        trace_id: trace ID.
        env_id: envelope ID.

    Returns:
        RememberIntent: 记忆/缓存意图.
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
    """构造 raise_command 意图.

    App.dispatch 阶段会识别这种 Intent, 把它转给 CommandBus.dispatch(cmd).

    Args:
        cmd: 命令对象.
        trace_id: trace ID.
        env_id: envelope ID.

    Returns:
        RaiseCommandIntent: 命令触发意图.
    """
    return RaiseCommandIntent(
        kind="raise_command",
        trace_id=trace_id,
        env_id=env_id,
        payload={"command": cmd},
    )


__all__ = [
    "AnyIntent",
    "AuditLogIntent",
    # TypedDict
    "AuditLogPayload",
    # 类型
    "Intent",
    "IntentKind",
    "RaiseCommandIntent",
    "RaiseCommandPayload",
    "RememberIntent",
    "RememberPayload",
    "SendFileIntent",
    "SendImageIntent",
    "SendTextIntent",
    # 工厂函数
    "audit_log",
    "raise_command",
    "remember",
    "send_file",
    "send_image",
    "send_text",
    # 工具
    "stamp_intent",
]
