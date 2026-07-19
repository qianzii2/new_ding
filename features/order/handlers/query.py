"""/订单 <id> — 查询订单。"""
from __future__ import annotations

from features.order.usecase import OrderUseCase
from features.shared import sender, text, SendText, handler, RegexRule, Target


@handler(
    name="order_query",
    rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=10,
)
async def order_query(env, send, *, order_usecase: OrderUseCase):
    assert env.match is not None
    order_id = env.match.group(1)
    sender_name = sender(env)
    result = await order_usecase.query(order_id, sender_name)
    return [SendText(result.content)]


__all__ = ["order_query"]