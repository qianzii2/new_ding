"""application UseCase 单测。"""

from __future__ import annotations

from features.order.usecase import OrderUseCase
from features.schedule.usecase import ScheduleUseCase
from features.order.model import Order
from features.order.model import OrderStatus
from features.schedule.model import Schedule
from features.schedule.model import ScheduleRepository
from features.schedule.model import ScheduleType
from features.order.repository import InMemoryOrderRepository
from features.schedule.repository import InMemoryScheduleRepository


class TestOrderUseCase:
    async def test_query_found(self) -> None:
        uc = OrderUseCase(InMemoryOrderRepository())
        result = await uc.query("12345", sender="张三")
        assert result.success
        assert "12345" in result.content
        assert "顺丰" in result.content

    async def test_query_not_found(self) -> None:
        uc = OrderUseCase(InMemoryOrderRepository())
        result = await uc.query("nonexistent")
        assert not result.success
        assert "没找到" in result.content

    async def test_handle_issue(self) -> None:
        uc = OrderUseCase(InMemoryOrderRepository())
        msg = await uc.handle_issue()
        assert "值班客服" in msg


class TestScheduleUseCase:
    async def test_today_oncall(self) -> None:
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        text = await uc.today_oncall()
        assert "值班" in text

    async def test_swap_success(self) -> None:
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        ok, msg = await uc.swap("张三", "钱七")
        assert ok
        assert "调班" in msg

    async def test_swap_fail_empty(self) -> None:
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        ok, _msg = await uc.swap("", "钱七")
        assert not ok

    async def test_swap_fail_not_in_table(self) -> None:
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        ok, _msg = await uc.swap("林九", "钱七")
        assert not ok

    async def test_urgent_broadcast(self) -> None:
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        text = await uc.urgent_broadcast("host down")
        assert "host down" in text
        assert "值班" in text