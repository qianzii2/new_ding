"""TopicRouterPillar 默认实现(PR-2)。

根据 envelope.topic 把 spec.fn 子集返回给 HandlerGroup 做预筛。
"""

from __future__ import annotations

from typing import Any

from ...contracts.semantic import (
    IntentAction, SemanticTopic, TopicRegistry, topic_from_type,
)
from ...runtime.logging import get_logger

logger = get_logger(__name__)


class TopicRouterPillar:
    """基于 TopicRegistry 订阅关系的预筛器。

    设计:
    - resolve(env.topic):
        - topic=None 时返回 None(让 HandlerGroup 退回 Rule 全匹配)。
        - topic=已知 topic 时,从 TopicRegistry 取该 topic 的订阅 fn 列表。
          若订阅列表为空,返回 None(同样退回全匹配,行为安全)。
        - topic=未知 topic 时,返回空列表(明确"无匹配 handler",短路 dispatch)。
    """

    def __init__(self, *, registry: TopicRegistry | None = None) -> None:
        self._registry = registry or TopicRegistry.instance()

    def resolve(self, topic: SemanticTopic | None) -> list[Any] | None:
        if topic is None:
            return None
        subs = self._registry.subscribers(topic)
        if not subs:
            logger.debug("TopicRouter 无订阅 | topic=%s", topic.action)
            return None  # 退回全匹配(行为安全)
        logger.debug(
            "TopicRouter 命中 | topic=%s | subscribers=%d",
            topic.action, len(subs),
        )
        return subs


_ = topic_from_type
_ = IntentAction


__all__ = ["TopicRouterPillar"]
