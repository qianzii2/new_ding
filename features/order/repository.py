"""InMemoryOrderRepository —— 进程内实现,与原 ``infrastructure/repositories.py`` 等价。"""
from __future__ import annotations

from features.order.model import Order, OrderRepository, OrderStatus


class InMemoryOrderRepository(OrderRepository):
    def __init__(self) -> None:
        self._orders: dict[str, Order] = {
            "12345": Order(
                order_id="12345", status=OrderStatus.SHIPPED,
                courier="顺丰", eta="明日 10:00 前送达",
            ),
            "88888": Order(
                order_id="88888", status=OrderStatus.REFUNDED,
                refund_at="2026-07-10",
            ),
            "00000": Order(
                order_id="00000", status=OrderStatus.PENDING,
                expire_at="今日 23:59",
            ),
        }

    async def get_by_id(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    async def save(self, order: Order) -> None:
        self._orders[order.order_id] = order


__all__ = ["InMemoryOrderRepository"]