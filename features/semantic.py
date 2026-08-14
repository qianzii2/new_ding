# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""features 层的业务语义定义.

业务 intent action 常量、以及给 ``RegexClassifier`` 用的关键词映射集中于此,
避免平台层 (corepkg) 硬编码业务领域 (订单 / 排班等).

``topic_from_type`` 在平台层做恒等映射 (action == type 字符串), 因此业务 action
无需注册, 这里只定义常量供业务 handler / 分类器引用.
"""

from __future__ import annotations

# 业务 intent action 常量 (值即 type 字符串)
ORDER_QUERY = "order.query"
ORDER_HELP = "order.help"
ORDER_ISSUE = "order.issue"
URGENT = "urgent"
SWAP = "swap"
ONCALL_TODAY = "oncall.today"

# 业务关键词 -> action (供 RegexClassifier 显式注入使用)
BUSINESS_CLASSIFIER_KEYWORDS: dict[str, tuple[str, ...]] = {
    ORDER_QUERY: ("订单", "order"),
    ORDER_HELP: ("帮助", "help"),
    ORDER_ISSUE: ("问题", "issue"),
    URGENT: ("紧急", "urgent"),
    SWAP: ("换班", "swap"),
    ONCALL_TODAY: ("今天谁值班", "oncall"),
}

__all__ = [
    "BUSINESS_CLASSIFIER_KEYWORDS",
    "ONCALL_TODAY",
    "ORDER_HELP",
    "ORDER_ISSUE",
    "ORDER_QUERY",
    "SWAP",
    "URGENT",
]
