"""/订单 — 显示查询用法。"""
from __future__ import annotations

from features.shared import sender, SendText, handler, RegexRule, Target


@handler(
    name="order_help",
    rules=[RegexRule(r"^/订单\s*$")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=20,
)
async def order_help(env, send):
    msg = f"@{sender(env)} 用法:/订单 <订单号>,例如 /订单 12345"
    return [SendText(msg)]


__all__ = ["order_help"]