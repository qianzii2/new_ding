# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""验证 ``@runtime_checkable`` Protocol 在实现层被真正满足.

挡"我实现了 Protocol, 但签名漂了 / 参数名错 / 缺方法"这类典型回归。
"""

from __future__ import annotations

import pytest

from tests.contract.asserts import expect_true

pytestmark = pytest.mark.contract


class _GoodClassifier:
    """满足 IntentClassifier 的最小实现."""

    async def classify(self, env):  # ruff:ignore[unused-method-argument] - type 演示
        from corepkg.contracts.semantic import topic_from_type

        return topic_from_type("order.query"), 1.0


class _MissingMethodClassifier:
    """故意不实现 classify — 应该被 Protocol 检测出."""


class _WrongSignatureClassifier:
    """签名错误(参数名漂了) — Protocol 不强制检查签名,故仍通过.

    这一行就是 contract 价值:记录"Protocol 是 duck typing 不校验签名"的限制,
    真正的签名检查交给 pyright/mypy。
    """

    async def classify(self):
        return None, 0.0


class TestIntentClassifierProtocol:
    @staticmethod
    def test_good_implementation_passes_runtimecheck() -> None:
        from corepkg.crosscutting.router import IntentClassifier

        expect_true(
            isinstance(_GoodClassifier(), IntentClassifier),
            "_GoodClassifier 应被识别为 IntentClassifier",
        )

    @staticmethod
    def test_missing_method_fails_runtimecheck() -> None:
        from corepkg.crosscutting.router import IntentClassifier

        expect_true(
            not isinstance(_MissingMethodClassifier(), IntentClassifier),
            "_MissingMethodClassifier 不应通过 IntentClassifier 检查",
        )

    @staticmethod
    def test_wrong_signature_still_passes_runtimecheck() -> None:
        """文档化限制:Protocol 是行为契约,不在运行时校验签名."""
        from corepkg.crosscutting.router import IntentClassifier

        # 这里我们故意检查"通过"——记录 Protocol 的局限性
        expect_true(
            isinstance(_WrongSignatureClassifier(), IntentClassifier),
            "Protocol 不校验签名 — 这是已知限制,签名校验交给静态类型",
        )


__all__ = ["TestIntentClassifierProtocol"]
