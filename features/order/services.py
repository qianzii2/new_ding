"""OrderService —— 纯业务规则,来自原 ``domain/services.py``。

* is_refundable / is_cancelable:Order 状态判定
* format:Order -> 多行中文描述

OrderUseCase 在 ``usecase.py``(为了保持原 API 形状 ``OrderUseCase(repository)``)。
"""
from __future__ import annotations

from features.order.model import Order, OrderStatus


class OrderService:
    def is_refundable(self, order: Order) -> bool:
        return order.status in (OrderStatus.PENDING, OrderStatus.PAID)

    def is_cancelable(self, order: Order) -> bool:
        # TODO: 当前业务规则与退款相同，若未来有分化需拆分
        return order.status in (OrderStatus.PENDING, OrderStatus.PAID)

    def format(self, order: Order) -> str:
        lines = [f"订单号: {order.order_id}", f"状态: {order.status.value}"]
        if order.courier:
            lines.append(f"快递: {order.courier}")
        if order.eta:
            lines.append(f"预计: {order.eta}")
        if order.refund_at:
            lines.append(f"退款时间: {order.refund_at}")
        if order.expire_at:
            lines.append(f"过期时间: {order.expire_at}")
        return "\n".join(lines)


__all__ = ["OrderService"]