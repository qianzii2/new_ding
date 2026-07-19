"""order.submit handler —— 提交订单。"""
from __future__ import annotations

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler

from features.order.usecase import OrderUseCase
from features.shared import parse_args, SendText


@handler(
    name="order_submit",
    rules=[KeywordRule("提交订单")],
    send_to=[Target(kind="bot", name="default", window="default")],
    deps=["order_usecase"],
    priority=15,
)
async def order_submit_handler(
    env: Envelope, send, *, order_usecase: OrderUseCase
) -> list[Intent]:
    args = parse_args(env)
    # 提交订单 <订单号> <产品> <数量>
    if len(args) < 4:
        return [SendText("用法:提交订单 <订单号> <产品> <数量>")]
    order_id, product, qty_raw = args[1], args[2], args[3]
    try:
        qty = int(qty_raw)
    except ValueError:
        return [SendText(f"数量必须是整数: {qty_raw}")]
    return await order_usecase.handle_submit(
        order_id=order_id, product=product, qty=qty,
    )


__all__ = ["order_submit_handler"]
