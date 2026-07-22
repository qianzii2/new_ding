# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""OrderUseCase - 应用层用例,与原 ``application/__init__.py`` 接口对齐.

签名(必须保持稳定以匹配 handlers/issue.py 等调用方):
    async def query(order_id, sender="同学") -> OrderResult
    async def handle_issue() -> str

OrderResult 字段(必须保持):success, order_id, content, sender.
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from features.order.services import OrderService

if TYPE_CHECKING:
    from corepkg.contracts.intent import Intent
    from features.order.model import OrderRepository


@dataclasses.dataclass
class OrderResult:
    """订单查询结果.

    Args:
        success: 是否成功.
        order_id: 订单 ID.
        content: 内容.
        sender: 发送者.
    """

    success: bool
    order_id: str
    content: str
    sender: str


class _OrderUseCase:
    """订单用例 - 接收 sender 用于回复文案的 @."""

    def __init__(self, repository: OrderRepository) -> None:
        self._repo = repository
        self._service = OrderService()

    async def query(self, order_id: str, sender: str = "同学") -> OrderResult:
        """查询订单.

        Args:
            order_id: 订单 ID.
            sender: 发送者.

        Returns:
            OrderResult: 查询结果.
        """
        order = await self._repo.get_by_id(order_id)
        if order is None:
            return OrderResult(
                success=False,
                order_id=order_id,
                content=f"@{sender} 没找到订单 {order_id}",
                sender=sender,
            )
        content = self._service.format(order)
        return OrderResult(
            success=True,
            order_id=order_id,
            content=f"@{sender} 订单 {order_id} 状态如下: \n{content}",
            sender=sender,
        )

    async def handle_issue(self) -> str:  # ruff:ignore[no-self-use]
        """处理工单.

        Returns:
            str: 响应消息.
        """
        return "已为您转接值班客服, 请稍候回复您的工单"

    async def handle_submit(  # ruff:ignore[no-self-use]
        self,
        order_id: str,
        product: str,
        qty: int,
    ) -> list[Intent]:
        """提交订单,返回 Intent list.

        Args:
            order_id: 订单 ID.
            product: 产品.
            qty: 数量.

        Returns:
            list[Intent]: Intent 列表.
        """
        from corepkg.contracts.intent import send_text  # ruff:ignore[import-outside-top-level]

        return [send_text(f"订单 {order_id} 提交成功: {product} x{qty}")]


OrderUseCase = _OrderUseCase


__all__ = ["OrderResult", "OrderUseCase"]
