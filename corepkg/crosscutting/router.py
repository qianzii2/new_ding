# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""智能路由钩子 (精简版).

接口:
- IntentClassifier.classify(env) -> (str | None, float)
- RegexClassifier: 基于文本关键词分类, confidence 1.0 / 0.0 二值
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from corepkg.contracts.envelope import Envelope
from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


@runtime_checkable
class IntentClassifier(Protocol):
    """语义分类器接口. 返回 (topic, confidence)."""

    async def classify(self, env: Envelope) -> tuple[str | None, float]:
        """对 envelope 做语义分类.

        Args:
            env: 待分类的 envelope.

        Returns:
            tuple[str | None, float]: topic 字符串或 None 与置信度 [0, 1].
        """
        ...


ClassifierFn = Callable[
    [Envelope], "tuple[str | None, float] | Awaitable[tuple[str | None, float]]"
]


class RegexClassifier:
    """基于 env.text 的关键词分类器.

    - 命中 topic 的 keywords 子串 -> 返回 (topic, 1.0)
    - 未命中 -> 返回 (None, 0.0), 调用方退回 Rule 链
    """

    def __init__(
        self,
        *,
        threshold: float = 0.7,
        keywords: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        self.threshold = threshold
        raw_keywords = keywords or {}
        self._keywords: dict[str, tuple[str, ...]] = {
            action: tuple(kw.lower() for kw in kws)
            for action, kws in raw_keywords.items()
        }

    async def classify(self, env: Envelope) -> tuple[str | None, float]:
        """对 envelope 做关键词分类."""
        text = (env.text or "").lower()
        for action, kws in self._keywords.items():
            for kw in kws:
                if kw in text:
                    return action, 1.0
        return None, 0.0


__all__ = ["ClassifierFn", "IntentClassifier", "RegexClassifier"]