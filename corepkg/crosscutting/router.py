# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""智能路由钩子..

只搭 Protocol + 默认 regex 实现. 不实装 LLM (原 LLMRouterStub 已删除,
如需接入 LLM, 直接实现 IntentClassifier Protocol 即可).

接口:
- IntentClassifier.classify(env) -> (SemanticTopic | None, float)
- RegexClassifier: 基于 topic_from_type 文本分类, confidence 1.0 / 0.0 二值
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from corepkg.contracts.envelope import Envelope
from corepkg.contracts.semantic import IntentAction, SemanticTopic
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


@runtime_checkable
class IntentClassifier(Protocol):
    """语义分类器接口. 返回 (topic, confidence)."""

    async def classify(self, env: Envelope) -> tuple[SemanticTopic | None, float]:
        """对 envelope 做语义分类.

        Args:
            env: 待分类的 envelope.

        Returns:
            tuple[SemanticTopic | None, float]: topic 或 None 与置信度 [0, 1].
        """
        ...


# 工厂别名, 方便测试 / 调用方显式类型化
ClassifierFn = Callable[
    [Envelope], "tuple[SemanticTopic | None, float] | Awaitable[tuple[SemanticTopic | None, float]]"
]


class _RegexClassifier:
    """基于 env.text 的关键词分类器.

    - 命中 topic 的 keywords 子串 -> 返回 (topic, 1.0)
    - 未命中 -> 返回 (None, 0.0), 调用方退回 Rule 链
    - threshold 字段仅占位, 业务方在 App.init 注入时可调, 默认 0.7

    Args:
        threshold: 置信度阈值, 默认 0.7.
        keywords: action -> 关键词元组 的映射; 为 None 时使用内置默认.
    """

    def __init__(
        self,
        *,
        threshold: float = 0.7,
        keywords: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        self.threshold = threshold
        # 默认 keyword -> action 映射; 业务可覆盖. 预 lower 一次, 避免 classify
        # 热路径对每个关键词重复调用 kw.lower() (与 env.text 已 lower 对齐).
        raw_keywords = keywords or {
            IntentAction.ORDER_QUERY: ("订单", "order"),
            IntentAction.ORDER_HELP: ("帮助", "help"),
            IntentAction.ORDER_ISSUE: ("问题", "issue"),
            IntentAction.URGENT: ("紧急", "urgent"),
            IntentAction.SWAP: ("换班", "swap"),
            IntentAction.ONCALL_TODAY: ("今天谁值班", "oncall"),
        }
        self._keywords: dict[str, tuple[str, ...]] = {
            action: tuple(kw.lower() for kw in kws)
            for action, kws in raw_keywords.items()
        }

    async def classify(self, env: Envelope) -> tuple[SemanticTopic | None, float]:
        """对 envelope 做关键词分类.

        Args:
            env: 待分类的 envelope.

        Returns:
            tuple[SemanticTopic | None, float]: 匹配到的 SemanticTopic 或 None,
            以及置信度 1.0 或 0.0.
        """
        text = (env.text or "").lower()
        for action, kws in self._keywords.items():
            for kw in kws:
                if kw in text:
                    topic = SemanticTopic(kind="intent", version=1, action=action)
                    return topic, 1.0
        return None, 0.0


RegexClassifier = _RegexClassifier


__all__ = ["ClassifierFn", "IntentClassifier", "RegexClassifier"]
