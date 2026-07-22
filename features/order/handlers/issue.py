# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""订单问题关键词 (<30 字符) - 转接客服。不阻断后续 plugin."""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.contracts.intent import Intent, send_text
from features.shared import RegexRule, Target, handler, text

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.sender import Sender


@handler(
    name="order_issue",
    rules=[RegexRule(r"(?<!\S)订单.{0,30}问题(?!\S)")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=30,
    block=False,
)
async def order_issue(env: Envelope, send: Sender) -> list[Intent]:  # ruff:ignore[unused-function-argument,unused-async]
    """处理订单问题关键词.

    Args:
        env: Envelope.
        send: Sender (未使用).

    Returns:
        list[Intent]: 转接客服消息.
    """
    # 装饰器 regex 已保证匹配,直接处理
    text(env)
    result = "您的订单问题已转接客服处理, 请稍候."
    return [send_text(result)]


__all__ = ["order_issue"]
