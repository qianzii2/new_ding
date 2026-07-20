# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""domain.services 单测."""

from __future__ import annotations

from datetime import UTC, datetime

from features.order.model import Order, OrderStatus
from features.order.services import OrderService
from features.schedule.model import Schedule, ScheduleType
from features.schedule.services import ScheduleService
from tests.unit.features.ft_asserts import expect_equal, expect_in, expect_true


class TestOrderService:
    """OrderService 单测."""

    def setup_method(self) -> None:
        """为每个测试用例准备 svc."""
        self.svc = OrderService()

    def test_refundable(self) -> None:
        """is_refundable 在不同状态下的返回值."""
        expect_true(
            self.svc.is_refundable(Order("1", OrderStatus.PENDING)),
            'self.svc.is_refundable(Order("1", OrderStatus.PENDING))',
        )
        expect_true(
            self.svc.is_refundable(Order("1", OrderStatus.PAID)),
            'self.svc.is_refundable(Order("1", OrderStatus.PAID))',
        )
        expect_true(
            not self.svc.is_refundable(Order("1", OrderStatus.SHIPPED)),
            'not self.svc.is_refundable(Order("1", OrderStatus.SHIPPED))',
        )
        expect_true(
            not self.svc.is_refundable(Order("1", OrderStatus.REFUNDED)),
            'not self.svc.is_refundable(Order("1", OrderStatus.REFUNDED))',
        )

    def test_format(self) -> None:
        """Format 返回格式化文本."""
        o = Order("42", OrderStatus.SHIPPED, courier="顺丰", eta="明日")
        text = self.svc.format(o)
        expect_in("订单号: 42", text, '"订单号: 42" in text')
        expect_in("顺丰", text, '"顺丰" in text')


class TestScheduleService:
    """ScheduleService 单测."""

    def setup_method(self) -> None:
        """为每个测试用例准备 svc."""
        self.svc = ScheduleService()

    def test_weekday(self) -> None:
        """工作日返回 WEEKDAY."""
        dt = datetime(2026, 7, 20, tzinfo=UTC)  # Monday
        expect_equal(
            self.svc.schedule_type_for(dt),
            ScheduleType.WEEKDAY,
            "self.svc.schedule_type_for(dt) == ScheduleType.WEEKDAY",
        )

    def test_weekend(self) -> None:
        """周末返回 WEEKEND."""
        dt = datetime(2026, 7, 18, tzinfo=UTC)  # Saturday
        expect_equal(
            self.svc.schedule_type_for(dt),
            ScheduleType.WEEKEND,
            "self.svc.schedule_type_for(dt) == ScheduleType.WEEKEND",
        )

    def test_format_oncall(self) -> None:
        """format_oncall 拼接值班表."""
        s = Schedule(schedule_type=ScheduleType.WEEKDAY, oncall_staff=["A", "B"])
        expect_in("A、B", self.svc.format_oncall(s), '"A、B" in self.svc.format_oncall(s)')

    def test_validate_swap_valid(self) -> None:
        """validate_swap 正常情况返回 True."""
        ok, msg = self.svc.validate_swap("A", "B")
        expect_true(ok, "ok")
        expect_equal(msg, "", 'msg == ""')

    def test_validate_swap_empty(self) -> None:
        """validate_swap 姓名为空返回 False."""
        ok, _msg = self.svc.validate_swap("", "B")
        expect_true(not ok, "not ok")

    def test_validate_swap_same(self) -> None:
        """validate_swap 姓名相同返回 False."""
        ok, _msg = self.svc.validate_swap("A", "A")
        expect_true(not ok, "not ok")
