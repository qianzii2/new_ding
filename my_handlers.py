# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""示例 handler — 规则在 @handler 装饰器中定义，不写 YAML."""

from __future__ import annotations

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import KeywordRule, RegexRule
from corepkg.runtime.handler import handler
from corepkg.runtime.sender import Sender


@handler(
    name="order_query",
    rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
    send_to=[Target(kind="bot", name="order_bot")],
    priority=10,
    allow_echo=True,
)
async def order_query(env: Envelope, send: Sender) -> list[Intent]:
    """查询订单。"""
    if env.match is None:
        return [send_text("查询失败, 请稍后重试")]
    order_id = env.match.group(1)
    return [send_text(f"订单 {order_id} 状态: 已发货")]


@handler(
    name="order_help",
    rules=[RegexRule(r"^/订单\s*$")],
    send_to=[Target(kind="bot", name="order_bot")],
    priority=20,
    allow_echo=True,
)
def order_help(env: Envelope, send: Sender) -> list[Intent]:
    """显示帮助。"""
    return [send_text("用法: /订单 <订单号>, 例如 /订单 12345")]


@handler(
    name="order_issue",
    rules=[RegexRule(r"(?:^|\s)订单.{0,30}问题(?:\s|$)")],
    send_to=[Target(kind="bot", name="order_bot")],
    priority=30,
    block=False,
    allow_echo=True,
)
def order_issue(env: Envelope, send: Sender) -> list[Intent]:
    """订单问题转接客服。"""
    return [send_text("您的订单问题已转接客服处理, 请稍候.")]


@handler(
    name="order_submit",
    rules=[KeywordRule("提交订单")],
    send_to=[Target(kind="bot", name="order_bot")],
    priority=15,
    allow_echo=True,
)
async def order_submit_handler(env: Envelope, send: Sender) -> list[Intent]:
    """提交订单。"""
    args = (env.text or "").strip().split()
    if len(args) < 4:
        return [send_text("用法: 提交订单 <订单号> <产品> <数量>")]
    return [send_text(f"订单 {args[1]} 提交成功: {args[2]} x{args[3]}")]