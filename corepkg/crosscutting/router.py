# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""智能路由钩子 (精简版).

接口:
- IntentClassifier.classify(env) -> (str | None, float)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from corepkg.contracts.envelope import Envelope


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


__all__ = ["ClassifierFn", "IntentClassifier"]