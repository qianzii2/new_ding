"""Intent - handler 声明"想做什么",不直接调用发钉钉 SDK。

设计要点:
- Intent 是声明式的,App 层 fan-out 时才真正执行。
- Intent 与 handler 返回值兼容:handler 可返回 Intent 列表,也可继续用 send.*。
- Event 是 bus 在组件之间流转的,与 Intent 不同(EmitIntentRaised 等会另行实现)。

PR-11:Intent 改 msgspec.Struct(frozen=True, kw_only=True)。工厂函数
SendText/Image/File/AuditLog/Remember 行为不变(只是内部 msgspec 构造)。
PR-12:Intent.kind 收紧为 Literal[IntentKind](开发期构造非法 kind 会被
msgspec.ValidationError 拦截)。同时新增 RaiseCommand 工厂函数(本 PR 仅
声明,payload 结构 {"command": cmd},真实落地由 PR-15 CommandBus 完成)。
"""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from .envelope import Target

IntentKind = Literal[
    "send_text",
    "send_image",
    "send_file",
    "audit_log",
    "remember",
    "raise_command",
]


class Intent(msgspec.Struct, frozen=True, kw_only=True):
    kind: IntentKind
    target: Target | None = None      # 涉及发送时使用;None = 非发送类
    payload: dict[str, Any] = msgspec.field(default_factory=dict)
    trace_id: str = ""
    env_id: str = ""                  # envelope.id 透传,供幂等去重


def SendText(
    text: str,
    target: Target | None = None,
    *,
    at: list[str] | None = None,
    is_at_all: bool = False,
) -> Intent:
    return Intent(
        kind="send_text",
        target=target,
        payload={"text": text, "at": at, "is_at_all": is_at_all},
    )


def SendImage(path_or_url: str, target: Target | None = None) -> Intent:
    return Intent(kind="send_image", target=target, payload={"path_or_url": path_or_url})


def SendFile(path: str, target: Target | None = None) -> Intent:
    return Intent(kind="send_file", target=target, payload={"path": path})


def AuditLog(action: str, **fields: Any) -> Intent:
    return Intent(kind="audit_log", payload={"action": action, **fields})


def Remember(key: str, value: Any, *, ttl: int | None = None) -> Intent:
    return Intent(kind="remember", payload={"key": key, "value": value, "ttl": ttl})


def RaiseCommand(cmd: Any) -> Intent:
    """PR-12 占位 / PR-15 落地。

    返回一个 Intent(kind="raise_command", payload={"command": cmd})。
    App.dispatch 阶段会识别这种 Intent,把它转给 CommandBus.dispatch(cmd)。
    """
    return Intent(kind="raise_command", payload={"command": cmd})


__all__ = [
    "Intent",
    "IntentKind",
    "SendText",
    "SendImage",
    "SendFile",
    "AuditLog",
    "Remember",
    "RaiseCommand",
]
