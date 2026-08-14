# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Semantic Topic - 语义化消息路由基础.

- ``SemanticTopic``: ``kind / version / action`` 三元组.
- ``IntentAction`` / ``EventAction``: 语义 action 命名空间.
- ``topic_from_type``: type 字符串 -> SemanticTopic 的恒等映射 (kind="intent").
- ``topic_from_event``: 事件 action -> SemanticTopic (kind="event").
- ``TopicRegistry``: 全局单例, 支持按 topic 订阅 handler.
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
    """intent action 命名空间.

    intent action 的值就是消息 type 字符串本身 (``topic_from_type`` 做恒等映射),
    因此无需逐个定义常量; ``UNKNOWN`` 是唯一需要显式定义的常量, 用于空 type 兜底.
    业务 action (order.query / urgent / ...) 定义在 ``features.semantic``.
    """

    UNKNOWN = "unknown"


class EventAction:
    """事件 action 命名空间 (event).

    事件 action 是平台级命名空间, 值不是 type 字符串 (如 handler.failed),
    因此仍需显式常量.
    """

    HANDLER_FAILED = "handler.failed"
    INTENT_RAISED = "intent.raised"
    MESSAGE_DELIVERED = "message.delivered"
    RATE_LIMIT_EXCEEDED = "rate_limit.exceeded"


def topic_from_type(type_str: str) -> SemanticTopic:
    """v4 type 字符串 -> v6 SemanticTopic (恒等映射: ``action == type_str``).

    - 空/None type 走 ``IntentAction.UNKNOWN`` 兜底.
    - 未知 type 不再降级为 UNKNOWN, 而是保留原始 type 作为 action,
      避免自定义 type 的语义信息丢失 (此前"白名单 + 未知回退 UNKNOWN"的设计
      要求平台层知道所有合法 type, 属历史包袱, 已移除).

    Args:
        type_str: v4 类型字符串.

    Returns:
        SemanticTopic: 对应的 SemanticTopic (kind="intent", version=1).
    """
    return SemanticTopic(kind="intent", version=1, action=type_str or IntentAction.UNKNOWN)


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
