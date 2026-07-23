# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""/订单 - 显示查询用法."""

from __future__ import annotations

from typing import TYPE_CHECKING

from features.shared import RegexRule, Target, handler, send_text, sender

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.contracts.intent import Intent
    from corepkg.runtime.sender import Sender


@handler(
    name="order_help",
    rules=[RegexRule(r"^/订单\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=20,
)
def order_help(env: Envelope, send: Sender) -> list[Intent]:  # ruff:ignore[unused-function-argument]
    """显示订单功能的使用帮助.

    Args:
        env: Envelope.
        send: Sender (未使用).

    Returns:
        list[Intent]: 帮助消息.
    """
    msg = f"@{sender(env)} 用法:/订单 <订单号>,例如 /订单 12345"
    return [send_text(msg)]


__all__ = ["order_help"]
