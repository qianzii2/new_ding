# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent - handler 声明"想做什么", 不直接调用发钉钉 SDK.

设计要点:
- Intent 是声明式的, App 层 fan-out 时才真正执行.
- Intent 与 handler 返回值兼容: handler 可返回 Intent 列表, 也可继续用 send.*.
- Event 是 bus 在组件之间流转的, 与 Intent 不同 (EmitIntentRaised 等会另行实现).

PR-11: Intent 改 msgspec.Struct(frozen=True, kw_only=True). 工厂函数
SendText/Image/File/AuditLog/Remember 行为不变 (只是内部 msgspec 构造).
PR-12: Intent.kind 收紧为 Literal[IntentKind] (开发期构造非法 kind 会被
msgspec.ValidationError 拦截). 同时新增 RaiseCommand 工厂函数 (本 PR 仅
声明, payload 结构 {"command": cmd}, 真实落地由 PR-15 CommandBus 完成).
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


class Intent(msgspec.Struct, frozen=True, kw_only=True):
    """声明式的"用户意图" - 由 App 层统一 fan-out 到 peer.

    Attributes:
        kind: intent 类型.
        target: 涉及发送时的目标; None 表示非发送类 (审计/记忆/命令).
        payload: 结构化负载, 由 fan-out 解释.
        trace_id: 透传 trace_id.
        env_id: envelope.id 透传, 供幂等去重.
    """

    kind: IntentKind
    target: Target | None = None  # 涉及发送时使用; None = 非发送类
    payload: dict[str, Any] = msgspec.field(default_factory=dict)
    trace_id: str = ""
    env_id: str = ""  # envelope.id 透传, 供幂等去重


def send_text(
    text: str,
    target: Target | None = None,
    *,
    at: list[str] | None = None,
    is_at_all: bool = False,
) -> Intent:
    """构造 send_text 意图.

    Args:
        text: 文本内容.
        target: 可选发送目标.
        at: 可选 @ 用户列表.
        is_at_all: 是否 @所有人.

    Returns:
        Intent: send_text 类型的 Intent.
    """
    return Intent(
        kind="send_text",
        target=target,
        payload={"text": text, "at": at, "is_at_all": is_at_all},
    )


def send_image(path_or_url: str, target: Target | None = None) -> Intent:
    """构造 send_image 意图.

    Args:
        path_or_url: 图片路径或 URL.
        target: 可选发送目标.

    Returns:
        Intent: send_image 类型的 Intent.
    """
    return Intent(kind="send_image", target=target, payload={"path_or_url": path_or_url})


def send_file(path: str, target: Target | None = None) -> Intent:
    """构造 send_file 意图.

    Args:
        path: 文件路径.
        target: 可选发送目标.

    Returns:
        Intent: send_file 类型的 Intent.
    """
    return Intent(kind="send_file", target=target, payload={"path": path})


def audit_log(action: str, **fields: Any) -> Intent:
    """构造 audit_log 意图.

    Args:
        action: 审计动作名.
        **fields: 审计附加字段.

    Returns:
        Intent: audit_log 类型的 Intent.
    """
    return Intent(kind="audit_log", payload={"action": action, **fields})


def remember(key: str, value: Any, *, ttl: int | None = None) -> Intent:
    """构造 remember 意图 (写到缓存).

    Args:
        key: 缓存 key.
        value: 缓存 value.
        ttl: 可选 TTL (秒).

    Returns:
        Intent: remember 类型的 Intent.
    """
    return Intent(kind="remember", payload={"key": key, "value": value, "ttl": ttl})


def raise_command(cmd: Any) -> Intent:
    """PR-12 占位 / PR-15 落地.

    返回一个 Intent(kind="raise_command", payload={"command": cmd}).
    App.dispatch 阶段会识别这种 Intent, 把它转给 CommandBus.dispatch(cmd).

    Args:
        cmd: 命令负载 (任意可序列化结构).

    Returns:
        Intent: raise_command 类型的 Intent.
    """
    return Intent(kind="raise_command", payload={"command": cmd})


# 兼容旧 API: 大写工厂函数名 (历史被 handler/测试大量使用).
# 这些 wrapper 复用小写实现, 避免代码重复.
SendText = send_text
SendImage = send_image
SendFile = send_file
AuditLog = audit_log
Remember = remember
RaiseCommand = raise_command


__all__ = [
    "AuditLog",
    "Intent",
    "IntentKind",
    "RaiseCommand",
    "Remember",
    "SendFile",
    "SendImage",
    "SendText",
    "audit_log",
    "raise_command",
    "remember",
    "send_file",
    "send_image",
    "send_text",
]
