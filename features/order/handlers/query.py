# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""/订单 <id> - 查询订单."""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.contracts.intent import Intent, send_text
from features.shared import RegexRule, Target, handler, sender

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope
    from corepkg.runtime.sender import Sender
    from features.order.usecase import OrderUseCase


@handler(
    name="order_query",
    rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=10,
)
async def order_query(
    env: Envelope,
    send: Sender,  # ruff:ignore[unused-function-argument]
    *,
    order_usecase: OrderUseCase,
) -> list[Intent]:
    """查询订单状态.

    Args:
        env: Envelope.
        send: Sender (未使用).
        order_usecase: 订单用例.

    Returns:
        list[Intent]: 订单状态消息.
    """
    if env.match is None:
        return [send_text("查询失败, 请稍后重试")]
    order_id = env.match.group(1)
    sender_name = sender(env)
    result = await order_usecase.query(order_id, sender_name)
    return [send_text(result.content)]


__all__ = ["order_query"]
