"""Order 领域模型 —— 纯 dataclass,与原 ``domain/__init__.py`` 字段完全一致。"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class OrderStatus(str, Enum):
    PENDING = "待支付"
    PAID = "已支付"
    SHIPPED = "已发货"
    REFUNDED = "已退款"
    CANCELED = "已取消"


@dataclass(frozen=True)
class Order:
    order_id: str
    status: OrderStatus
    courier: str | None = None
    eta: str | None = None
    refund_at: str | None = None
    expire_at: str | None = None


class OrderRepository(Protocol):
    async def get_by_id(self, order_id: str) -> Order | None: ...
    async def save(self, order: Order) -> None: ...


__all__ = ["Order", "OrderStatus", "OrderRepository"]
