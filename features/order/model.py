# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Order 领域模型 -- 纯 dataclass,与原 ``domain/__init__.py`` 字段完全一致."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol


class OrderStatus(StrEnum):
    """Order 状态枚举."""

    PENDING = "待支付"
    PAID = "已支付"
    SHIPPED = "已发货"
    REFUNDED = "已退款"
    CANCELED = "已取消"


@dataclass(frozen=True)
class Order:
    """订单数据类.

    Args:
        order_id: 订单 ID.
        status: 订单状态.
        courier: 快递信息.
        eta: 预计到达时间.
        refund_at: 退款时间.
        expire_at: 过期时间.
    """

    order_id: str
    status: OrderStatus
    courier: str | None = None
    eta: str | None = None
    refund_at: str | None = None
    expire_at: str | None = None


class OrderRepository(Protocol):
    """Order 仓储接口."""

    async def get_by_id(self, order_id: str) -> Order | None:
        """根据订单 ID 获取订单.

        Args:
            order_id: 订单 ID.

        Returns:
            Order | None: 订单或 None.
        """

    async def save(self, order: Order) -> None:
        """保存订单.

        Args:
            order: 订单.
        """


__all__ = ["Order", "OrderRepository", "OrderStatus"]
