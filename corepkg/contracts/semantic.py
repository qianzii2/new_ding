# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Semantic Topic - 语义化消息路由基础.

v6/v8 重构引入, 把 v4 的 `type` 字符串升级为可演化的 SemanticTopic.
- `SemanticTopic`: `kind / version / action` 三元组
- `IntentAction` / `EventAction`: v4 type -> 语义 action 的命名空间
- `topic_from_type(type_str)`: v4 type 字符串 -> SemanticTopic 的映射函数
- `TopicRegistry`: 全局单例, 允许 plugin 动态注册新 action.

PR-1 范围: 本模块默认激活, 只提供"生产"侧 (把 type 转 topic), 不消费侧 (不引入
Container.topic, 留给 PR-2). 这保证 PR-1 改动对既有行为零侵入.
PR-3: Envelope.topic 字段已从 Envelope 顶层挪入 Envelope.meta: SemanticMeta,
通过 env.topic property 保持 API 兼容; SemanticTopic 本身无改动.
PR-11: SemanticTopic 由 dataclass(frozen=True) 升级为 msgspec.Struct.
TopicRegistry 仍保持普通类 (内部字典与 callable, 与 msgspec 无关).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any, Literal

import msgspec

if TYPE_CHECKING:
    from collections.abc import Callable


class SemanticTopic(msgspec.Struct, frozen=True, kw_only=True):
    """语义化 topic.

    - `kind`: intent 表示"我想做什么"; event 表示"发生了什么".
    - `version`: 语义版本, future schema 演化时递增.
    - `action`: 命名空间常量, 见 IntentAction / EventAction.
    """

    kind: Literal["intent", "event"]
    version: int
    action: str


class IntentAction:
    """v4 type 字符串 -> v6 语义 action 的命名空间 (intent)."""

    ORDER_QUERY = "order.query"
    ORDER_HELP = "order.help"
    ORDER_ISSUE = "order.issue"
    URGENT = "urgent"
    SWAP = "swap"
    ONCALL_TODAY = "oncall.today"
    TICK_FIRE = "tick.fire"
    ERP_MESSAGE = "erp.message"
    DINGTALK_MESSAGE = "dingtalk.message"
    UNKNOWN = "unknown"


class EventAction:
    """事件 action 命名空间 (event)."""

    HANDLER_FAILED = "handler.failed"
    INTENT_RAISED = "intent.raised"
    MESSAGE_DELIVERED = "message.delivered"
    RATE_LIMIT_EXCEEDED = "rate_limit.exceeded"


_TYPE_TO_ACTION: dict[str, str] = {
    "order.query": IntentAction.ORDER_QUERY,
    "order.help": IntentAction.ORDER_HELP,
    "order.issue": IntentAction.ORDER_ISSUE,
    "urgent": IntentAction.URGENT,
    "swap": IntentAction.SWAP,
    "oncall.today": IntentAction.ONCALL_TODAY,
    "tick.fire": IntentAction.TICK_FIRE,
    "erp.message": IntentAction.ERP_MESSAGE,
    "dingtalk.message": IntentAction.DINGTALK_MESSAGE,
}


def topic_from_type(type_str: str) -> SemanticTopic:
    """v4 type 字符串 -> v6 SemanticTopic. 未知 type 走 UNKNOWN.

    设计:
    - 不抛异常, 未知 type 走 IntentAction.UNKNOWN, 保留 trace.
    - 默认 kind="intent", 因为现有 type 都是 intent 来源.
    - version 固定 1, 等真正演化再加 v2.

    Args:
        type_str: v4 类型字符串.

    Returns:
        SemanticTopic: 对应的 SemanticTopic.
    """
    action = _TYPE_TO_ACTION.get(type_str or "", IntentAction.UNKNOWN)
    return SemanticTopic(kind="intent", version=1, action=action)


def topic_from_event(event_action: str) -> SemanticTopic:
    """事件 action 字符串 -> SemanticTopic(kind="event").

    Args:
        event_action: 事件 action 名.

    Returns:
        SemanticTopic: 对应的 SemanticTopic.
    """
    return SemanticTopic(kind="event", version=1, action=event_action)


class _TopicRegistry:
    """全局 topic 注册表. plugin 可动态注册新 action.

    PR-1 仅暴露基础 CRUD; PR-2 才会被 Container / HandlerGroup 消费.
    PR-14 Saga 的 step 注册入口复用本类的 `subscribe` / `subscribers`.
    """

    _instance: TopicRegistry | None = None

    @classmethod
    def instance(cls) -> TopicRegistry:
        """获取全局单例.

        注意: 方法名不叫 `global()` 是因为 `global` 在类方法体里是 Python 关键字,
        会让调用方在某些上下文出现 SyntaxError (详见 tests/core/test_semantic.py).

        Returns:
            TopicRegistry: 全局单例实例.
        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """测试用: 清空全局单例."""
        cls._instance = None

    def __init__(self) -> None:
        self._handlers: dict[SemanticTopic, list[Callable[..., Any]]] = {}

    def subscribe(self, topic: SemanticTopic, handler: Callable[..., Any]) -> None:
        """注册 handler 到 topic. 同一个 topic 允许多 handler (类似 pubsub).

        重复订阅同一 handler 时会去重，保持幂等性。

        Args:
            topic: 订阅 topic.
            handler: 回调函数.
        """
        bucket = self._handlers.setdefault(topic, [])
        # 去重: 如果 handler 已存在，不追加
        if handler not in bucket:
            bucket.append(handler)

    def unsubscribe(self, topic: SemanticTopic, handler: Callable[..., Any]) -> None:
        """取消订阅.

        Args:
            topic: 订阅 topic.
            handler: 之前注册的回调.
        """
        bucket = self._handlers.get(topic)
        if bucket is None:
            return
        with contextlib.suppress(ValueError):
            bucket.remove(handler)

    def subscribers(self, topic: SemanticTopic) -> list[Callable[..., Any]]:
        """返回 topic 的订阅列表 (拷贝, 允许调用方修改不影响内部).

        Args:
            topic: 订阅 topic.

        Returns:
            list[Callable[..., Any]]: 订阅列表 (拷贝).
        """
        return list(self._handlers.get(topic, []))

    def clear(self) -> None:
        """清空所有订阅. 测试用."""
        self._handlers.clear()


TopicRegistry = _TopicRegistry


__all__ = [
    "EventAction",
    "IntentAction",
    "SemanticTopic",
    "TopicRegistry",
    "topic_from_event",
    "topic_from_type",
]
