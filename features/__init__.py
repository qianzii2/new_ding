# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""features - 业务能力模块..

原则:
- 每个 feature 自包含:model + repository + services + usecase + handlers(,可选 _common.py).
- handler / service / repository 都从 platform 层导入,反之禁止.
- 不在 features 间直接互引用;需要共享 → 抽到 shared/.

子模块:
- order:    订单查询/帮助/提交 + 工单转接
- schedule: 值班/换班/紧急排程
- shared:   跨 feature 共享工具(若未来出现)
"""

from features.order.handlers import help as order_help
from features.order.handlers import issue as order_issue
from features.order.handlers import query as order_query
from features.order.handlers import submit as order_submit
from features.order.model import Order, OrderRepository, OrderStatus
from features.order.repository import InMemoryOrderRepository
from features.order.services import OrderService
from features.order.usecase import OrderResult, OrderUseCase
from features.schedule.handlers import oncall as schedule_oncall
from features.schedule.handlers import swap as schedule_swap
from features.schedule.handlers import urgent as schedule_urgent
from features.schedule.model import Schedule, ScheduleRepository, ScheduleType
from features.schedule.repository import InMemoryScheduleRepository
from features.schedule.services import ScheduleService
from features.schedule.usecase import ScheduleUseCase

__all__ = [
    "InMemoryOrderRepository",
    "InMemoryScheduleRepository",
    # order
    "Order",
    "OrderRepository",
    "OrderResult",
    "OrderService",
    "OrderStatus",
    "OrderUseCase",
    # schedule
    "Schedule",
    "ScheduleRepository",
    "ScheduleService",
    "ScheduleType",
    "ScheduleUseCase",
    "order_help",
    "order_issue",
    "order_query",
    "order_submit",
    "schedule_oncall",
    "schedule_swap",
    "schedule_urgent",
]
