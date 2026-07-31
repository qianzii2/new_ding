# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""features.order - 订单能力聚合..

子模块:
- model.py        Order + OrderStatus + OrderRepository Protocol
- repository.py   InMemoryOrderRepository(测试/进程内默认实现)
- services.py     OrderService(纯业务规则)
- usecase.py      OrderUseCase(应用层用例,持 repo + service)
- handlers/       query / help / issue 命令处理(@handler)
"""

from features.order.handlers import help as order_help
from features.order.handlers import issue as order_issue
from features.order.handlers import query as order_query
from features.order.model import Order, OrderRepository, OrderStatus
from features.order.repository import InMemoryOrderRepository
from features.order.services import OrderService
from features.order.usecase import OrderResult, OrderUseCase

__all__ = [
    "InMemoryOrderRepository",
    "Order",
    "OrderRepository",
    "OrderResult",
    "OrderService",
    "OrderStatus",
    "OrderUseCase",
    "order_help",
    "order_issue",
    "order_query",
]
