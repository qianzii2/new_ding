# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""order.submit handler - 提交订单."""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent, SendText
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler
from features.shared import parse_args

if TYPE_CHECKING:
    from corepkg.runtime.sender import Sender
    from features.order.usecase import OrderUseCase

# 提交订单参数最小数量: 提交订单 <订单号> <产品> <数量>
_SUBMIT_MIN_ARGS = 4


@handler(
    name="order_submit",
    rules=[KeywordRule("提交订单")],
    send_to=[Target(kind="bot", name="default", window="default")],
    deps=["order_usecase"],
    priority=15,
)
async def order_submit_handler(
    env: Envelope,
    send: Sender,  # ruff:ignore[unused-function-argument]
    *,
    order_usecase: OrderUseCase,
) -> list[Intent]:
    """处理订单提交.

    Args:
        env: Envelope.
        send: Sender (未使用).
        order_usecase: 订单用例.

    Returns:
        list[Intent]: 处理结果消息.
    """
    args = parse_args(env)
    if len(args) < _SUBMIT_MIN_ARGS:
        return [SendText("用法:提交订单 <订单号> <产品> <数量>")]
    order_id, product, qty_raw = args[1], args[2], args[3]
    try:
        qty = int(qty_raw)
    except ValueError:
        return [SendText(f"数量必须是整数: {qty_raw}")]
    return await order_usecase.handle_submit(
        order_id=order_id,
        product=product,
        qty=qty,
    )


__all__ = ["order_submit_handler"]
