# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""OrderService - 纯业务规则,来自原 ``domain/services.py``.

* is_refundable / is_cancelable:Order 状态判定
* format:Order -> 多行中文描述

OrderUseCase 在 ``usecase.py``(为了保持原 API 形状 ``OrderUseCase(repository)``).
"""

from __future__ import annotations

from features.order.model import Order, OrderStatus


class OrderService:
    """订单业务服务."""

    @staticmethod
    def is_refundable(order: Order) -> bool:
        """判断订单是否可退款.

        Args:
            order: 订单.

        Returns:
            bool: 是否可退款.
        """
        return order.status in {OrderStatus.PENDING, OrderStatus.PAID}

    @staticmethod
    def is_cancelable(order: Order) -> bool:
        """判断订单是否可取消.

        Args:
            order: 订单.

        Returns:
            bool: 是否可取消.
        """
        return order.status in {OrderStatus.PENDING, OrderStatus.PAID}

    @staticmethod
    def format(order: Order) -> str:
        """格式化订单为多行中文描述.

        Args:
            order: 订单.

        Returns:
            str: 格式化的订单描述.
        """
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
