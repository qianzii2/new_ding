"""OrderUseCase —— 应用层用例,与原 ``application/__init__.py`` 接口对齐。

签名(必须保持稳定以匹配 handlers/issue.py 等调用方):
    async def query(order_id, sender="同学") -> OrderResult
    async def handle_issue() -> str

OrderResult 字段(必须保持):success, order_id, content, sender。
"""
from __future__ import annotations

import dataclasses
from typing import Any

from features.order.model import OrderRepository
from features.order.services import OrderService


@dataclasses.dataclass
class OrderResult:
    success: bool
    order_id: str
    content: str
    sender: str


class OrderUseCase:
    """订单用例 - 接收 sender 用于回复文案的 @。"""

    def __init__(self, repository: OrderRepository) -> None:
        self._repo = repository
        self._service = OrderService()

    async def query(self, order_id: str, sender: str = "同学") -> OrderResult:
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
            content=f"@{sender} 订单 {order_id} 状态如下：\n{content}",
            sender=sender,
        )

    async def handle_issue(self) -> str:
        return "已为您转接值班客服，请稍候回复您的工单"

    async def handle_submit(
        self, order_id: str, product: str, qty: int
    ) -> list[Intent]:
        """提交订单,返回 Intent list。
        
        注意:这是半成品示例,真实场景应写库并返回完整结果。
        保留 'Intent' 字符串引用是为了保持与 OrderUseCase 其他方法的
        import 时机一致(避免在模块顶部触发对 corepkg 的循环导入)。
        """
        from corepkg.contracts.intent import Intent, SendText  # noqa: F811
        # 简单实现:直接返回成功消息(真实场景应写库)
        return [SendText(f"订单 {order_id} 提交成功: {product} x{qty}")]


__all__ = ["OrderResult", "OrderUseCase"]