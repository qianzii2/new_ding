# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TopicRouterPillar 默认实现 (精简版).

根据 envelope.topic 字符串 返回 handler 子集给 HandlerGroup 做预筛.
去掉 SemanticTopic/TopicRegistry 依赖, 改为简单的 dict 订阅.
"""

from __future__ import annotations

from typing import Any

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class TopicRouterPillar:
    """基于 topic 字符串的预筛器.

    设计:
    - resolve(topic):
        - topic=None 时返回 None (让 HandlerGroup 退回 Rule 全匹配).
        - topic=已知 topic 时, 返回订阅的函数列表.
        - topic=未知 topic 时, 返回 None (同样退回全匹配, 行为安全).
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Any]] = {}

    def subscribe(self, topic: str, handler: Any) -> None:
        """订阅 topic."""
        if topic not in self._subscribers:
            self._subscribers[topic] = []
        if handler not in self._subscribers[topic]:
            self._subscribers[topic].append(handler)

    def resolve(self, topic: str | None) -> list[Any] | None:
        """解析 topic 对应的订阅函数列表.

        Args:
            topic: 字符串 topic 或 None.

        Returns:
            list[Any] | None: 订阅函数列表; topic 为 None 或无订阅时返回 None.
        """
        if topic is None:
            return None
        subs = self._subscribers.get(topic)
        if not subs:
            logger.debug("TopicRouter 无订阅 | topic=%s", topic)
            return None
        logger.debug(
            "TopicRouter 命中 | topic=%s | subscribers=%d",
            topic,
            len(subs),
        )
        return subs


__all__ = ["TopicRouterPillar"]