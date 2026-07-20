# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""InMemoryOrderRepository - 进程内实现,与原 ``infrastructure/repositories.py`` 等价."""

from __future__ import annotations

from typing import override

from features.order.model import Order, OrderRepository, OrderStatus


class _InMemoryOrderRepository(OrderRepository):
    """内存实现订单仓储."""

    def __init__(self) -> None:
        self._orders: dict[str, Order] = {
            "12345": Order(
                order_id="12345",
                status=OrderStatus.SHIPPED,
                courier="顺丰",
                eta="明日 10:00 前送达",
            ),
            "88888": Order(
                order_id="88888",
                status=OrderStatus.REFUNDED,
                refund_at="2026-07-10",
            ),
            "00000": Order(
                order_id="00000",
                status=OrderStatus.PENDING,
                expire_at="今日 23:59",
            ),
        }

    @override
    async def get_by_id(self, order_id: str) -> Order | None:
        """根据订单 ID 获取订单.

        Args:
            order_id: 订单 ID.

        Returns:
            Order | None: 订单或 None.
        """
        return self._orders.get(order_id)

    @override
    async def save(self, order: Order) -> None:
        """保存订单.

        Args:
            order: 订单.
        """
        self._orders[order.order_id] = order


InMemoryOrderRepository = _InMemoryOrderRepository


__all__ = ["InMemoryOrderRepository"]
