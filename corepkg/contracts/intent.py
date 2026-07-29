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


class AuditLogPayload(dict[str, Any]):
    """audit_log 意图的 payload 结构.

    使用 dict 而非 TypedDict, 因为 **fields 是动态的,
    TypedDict 无法声明未知字段.
    """


class RememberPayload(dict[str, Any]):
    """remember 意图的 payload 结构."""


class RaiseCommandPayload(dict[str, Any]):
    """raise_command 意图的 payload 结构."""


# ---------------------------------------------------------------------------
# Intent 基类（仅包含共享字段）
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


# ---------------------------------------------------------------------------
# 发送文本意图（类型安全）
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 工厂函数（推荐入口）
# ---------------------------------------------------------------------------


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

    Returns:
        RememberIntent: 记忆/缓存意图.
    """
    payload: RememberPayload = {"key": key, "value": value}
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

    Returns:
        RaiseCommandIntent: 命令触发意图.
    """
    return RaiseCommandIntent(
        kind="raise_command",
        trace_id=trace_id,
        env_id=env_id,
        payload={"command": cmd},
    )


# ---------------------------------------------------------------------------
# 向后兼容：保留 Intent 基类
# ---------------------------------------------------------------------------

# 注意：移除 Intent = AnyIntent 别名，因为 isinstance(x, UnionType) 在运行时会导致 TypeError。
# 正确的用法是：
#   - isinstance(x, SendTextIntent)  # 检查具体子类
#   - isinstance(x, (SendTextIntent, SendImageIntent))  # 检查多个子类
#
# 已检查所有 isinstance(Intent) 调用，均使用具体子类检查，故 Intent 保持为基类。
# 如果有代码使用 Intent 作为联合类型，需要改为导入具体类型后使用 Union。
#


__all__ = [
    # 类型
    "Intent",
    "AnyIntent",
    "IntentKind",
    "SendTextIntent",
    "SendImageIntent",
    "SendFileIntent",
    "AuditLogIntent",
    "RememberIntent",
    "RaiseCommandIntent",
    # TypedDict
    "AuditLogPayload",
    "RememberPayload",
    "RaiseCommandPayload",
    # 工厂函数
    "audit_log",
    "raise_command",
    "remember",
    "send_file",
    "send_image",
    "send_text",
]
