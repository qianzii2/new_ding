# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""application UseCase 单测。."""

from __future__ import annotations

from features.order.repository import InMemoryOrderRepository
from features.order.usecase import OrderUseCase
from features.schedule.repository import InMemoryScheduleRepository
from features.schedule.usecase import ScheduleUseCase
from tests.unit.features.ft_asserts import expect_in, expect_true


class TestOrderUseCase:
    """OrderUseCase 测试."""

    @staticmethod
    async def test_query_found() -> None:
        """查询存在的订单返回成功."""
        uc = OrderUseCase(InMemoryOrderRepository())
        result = await uc.query("12345", sender="张三")
        expect_true(result.success, "result.success")
        expect_in("12345", result.content, '"12345" in result.content')
        expect_in("顺丰", result.content, '"顺丰" in result.content')

    @staticmethod
    async def test_query_not_found() -> None:
        """查询不存在的订单返回失败."""
        uc = OrderUseCase(InMemoryOrderRepository())
        result = await uc.query("nonexistent")
        expect_true(not result.success, "not result.success")
        expect_in("没找到", result.content, '"没找到" in result.content')

    @staticmethod
    async def test_handle_issue() -> None:
        """handle_issue 返回默认值."""
        uc = OrderUseCase(InMemoryOrderRepository())
        msg = await uc.handle_issue()
        expect_true("值班客服" in msg, '"值班客服" in msg')


class TestScheduleUseCase:
    """ScheduleUseCase 测试."""

    @staticmethod
    async def test_today_oncall() -> None:
        """today_oncall 返回值班信息."""
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        text = await uc.today_oncall()
        expect_in("值班", text, '"值班" in text')

    @staticmethod
    async def test_swap_success() -> None:
        """Swap 成功."""
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        ok, msg = await uc.swap("张三", "钱七")
        expect_true(ok, "ok")
        expect_in("调班", msg, '"调班" in msg')

    @staticmethod
    async def test_swap_fail_empty() -> None:
        """Swap 失败因为姓名为空."""
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        ok, _msg = await uc.swap("", "钱七")
        expect_true(not ok, "not ok")

    @staticmethod
    async def test_swap_fail_not_in_table() -> None:
        """Swap 失败因为姓名不在表内."""
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        ok, _msg = await uc.swap("林九", "钱七")
        expect_true(not ok, "not ok")

    @staticmethod
    async def test_urgent_broadcast() -> None:
        """urgent_broadcast 返回广播消息."""
        uc = ScheduleUseCase(InMemoryScheduleRepository())
        text = await uc.urgent_broadcast("host down")
        expect_in("host down", text, '"host down" in text')
        expect_in("值班", text, '"值班" in text')
