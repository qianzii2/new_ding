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

# HealthStatus 是 StrEnum, 值 == 名字 (如 "ALIVE"), 与之前字段 ``str``
# 在 JSON 序列化字节级一致. 改成 enum 后类型检查更严格, 但因为
# PeerHealthChanged 从未被生产代码 publish, 也无 consumer 做 str 解码,
# 改类型是安全的 (只有单元测试在构造/解事件时用到, 见 test_events.py).
from corepkg.runtime.health_monitor import HealthStatus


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


class CardCallbackReceived(msgspec.Struct, frozen=True, kw_only=True):
    """交互卡片点击回调事件.

    当用户在卡片上点击按钮时触发。
    """

    card_instance_id: str
    callback_route_key: str
    action: str  # 按钮标识
    user_id: str
    user_name: str = ""
    data: dict[str, Any] = msgspec.field(default_factory=dict)
    trace_id: str = ""


# ============================================================
# 健康检查事件
# ============================================================


class PeerHealthChanged(msgspec.Struct, frozen=True, kw_only=True):
    """对端健康状态变更时发布..

    用于告警,监控等.

    字段类型从 ``str`` 收紧为 :class:`HealthStatus` (StrEnum).
    因为 :class:`HealthStatus` 的 ``.value == .name``, msgspec JSON 序列化
    字节级兼容 (写入/读出仍是 "ALIVE" / "DEAD" 等字面量), 但消费者拿到
    的是 enum 实例而非裸字符串, 避免散落 ``== "ALIVE"`` 拼写错误.

    注意: 本事件类型从未被生产路径发布 (``health_monitor._check_peer``
    只更新 ``PeerHealthStatus`` 快照, 不发事件), 保留它仅为支持未来扩展
    与单测 roundtrip 验证. 等真实发布方落地后, 字段类型仍然是稳定契约.
    """

    peer_name: str
    peer_host: str
    old_status: HealthStatus
    new_status: HealthStatus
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
    """对端节点重启成功时发布..

    历史注记: 本事件类型在仓库内**未被任何生产路径发布** ——
    :class:`corepkg.runtime.health_monitor.HealthMonitor` 当前仅在
    ``_check_peer`` 内更新 ``PeerHealthStatus`` 快照, 不发此事件.
    保留在 ``__all__`` 是为未来扩展点 (重启命令执行结果 + 告警), 与
    :class:`PeerHealthChanged` 的保留理由一致. 调用方拿到此事件应预期
    "目前没有生产 source 触发", 仅用于测试 roundtrip 与未来 hook.
    """

    peer_name: str
    success: bool
    message: str


__all__ = [
    "AuditLogRaised",
    "CardCallbackReceived",
    "HandlerFailed",
    "IntentRaised",
    "MessageDelivered",
    "PeerDied",
    "PeerHealthChanged",
    "PeerRestarted",
]
