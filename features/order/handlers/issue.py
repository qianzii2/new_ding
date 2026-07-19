"""订单问题关键词 (<30 字符) — 转接客服。不阻断后续 plugin。"""
from __future__ import annotations

from features.shared import text, SendText, handler, RegexRule, Target


@handler(
    name="order_issue",
    rules=[RegexRule(r"(?<!\S)订单.{0,30}问题(?!\S)")],
    send_to=[Target(kind="bot", name="default", window="default")],
    priority=30,
    block=False,
)
async def order_issue(env, send):
    # 装饰器 regex 已保证匹配,直接处理
    msg = text(env)
    result = f"您的订单问题已转接客服处理，请稍候。"
    return [SendText(result)]


__all__ = ["order_issue"]