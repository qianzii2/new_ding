"""domain.services 单测。"""

from __future__ import annotations

from datetime import datetime

from features.order.model import Order
from features.order.model import OrderStatus
from features.order.services import OrderService
from features.schedule.model import Schedule
from features.schedule.model import ScheduleType
from features.schedule.services import ScheduleService


class TestOrderService:
    def setup_method(self) -> None:
        self.svc = OrderService()

    def test_refundable(self) -> None:
        assert self.svc.is_refundable(Order("1", OrderStatus.PENDING))
        assert self.svc.is_refundable(Order("1", OrderStatus.PAID))
        assert not self.svc.is_refundable(Order("1", OrderStatus.SHIPPED))
        assert not self.svc.is_refundable(Order("1", OrderStatus.REFUNDED))

    def test_format(self) -> None:
        o = Order("42", OrderStatus.SHIPPED, courier="顺丰", eta="明日")
        text = self.svc.format(o)
        assert "订单号: 42" in text
        assert "顺丰" in text


class TestScheduleService:
    def setup_method(self) -> None:
        self.svc = ScheduleService()

    def test_weekday(self) -> None:
        # 找一个工作日
        dt = datetime(2026, 7, 20)  # Monday
        assert self.svc.schedule_type_for(dt) == ScheduleType.WEEKDAY

    def test_weekend(self) -> None:
        dt = datetime(2026, 7, 18)  # Saturday
        assert self.svc.schedule_type_for(dt) == ScheduleType.WEEKEND

    def test_format_oncall(self) -> None:
        s = Schedule(schedule_type=ScheduleType.WEEKDAY, oncall_staff=["A", "B"])
        assert "A、B" in self.svc.format_oncall(s)

    def test_validate_swap_valid(self) -> None:
        ok, msg = self.svc.validate_swap("A", "B")
        assert ok and msg == ""

    def test_validate_swap_empty(self) -> None:
        ok, msg = self.svc.validate_swap("", "B")
        assert not ok

    def test_validate_swap_same(self) -> None:
        ok, _msg = self.svc.validate_swap("A", "A")
        assert not ok