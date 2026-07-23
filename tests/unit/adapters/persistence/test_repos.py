# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""infrastructure 单测:不依赖 Playwright 真实启动。."""

from __future__ import annotations

import tempfile

from adapters.persistence.storage import JsonFileStorage, MemoryCache

from features.order.model import Order, OrderStatus
from features.order.repository import InMemoryOrderRepository
from features.schedule.repository import InMemoryScheduleRepository
from tests.unit.adapters.asserts import expect_equal, expect_is_none


class _TestInMemoryOrderRepo:
    """InMemoryOrderRepository 测试。."""

    @staticmethod
    async def test_seed_data() -> None:
        """验证初始数据种子.

        Raises:
            AssertionError: 验证失败.
        """
        repo = InMemoryOrderRepository()
        o = await repo.get_by_id("12345")
        if o is None:
            msg = "o is None"
            raise AssertionError(msg)
        expect_equal(o.courier, "顺丰", 'o.courier == "顺丰"')

    @staticmethod
    async def test_save() -> None:
        """验证保存订单."""
        repo = InMemoryOrderRepository()
        await repo.save(Order("999", OrderStatus.PAID))
        expect_equal(
            (await repo.get_by_id("999")).status,
            OrderStatus.PAID,
            '(await repo.get_by_id("999")).status == OrderStatus.PAID',
        )


class _TestInMemoryScheduleRepo:
    """InMemoryScheduleRepository 测试。."""

    @staticmethod
    async def test_swap() -> None:
        """验证换班功能.

        Raises:
            AssertionError: 验证失败.
        """
        repo = InMemoryScheduleRepository()
        result = await repo.swap("张三", "钱七")
        if result is not True:
            msg = "swap should return True"
            raise AssertionError(msg)
        s = await repo.get_today()
        if "钱七" not in s.oncall_staff:
            msg = '"钱七" should be in oncall_staff'
            raise AssertionError(msg)


class _TestMemoryCache:
    """MemoryCache 测试。."""

    @staticmethod
    async def test_basic() -> None:
        """验证基本读写删除."""
        c = MemoryCache()
        await c.set("k", 1)
        expect_equal(await c.get("k"), 1, 'await c.get("k") == 1')
        await c.delete("k")
        expect_is_none(await c.get("k"), 'await c.get("k") is None')

    @staticmethod
    async def test_len() -> None:
        """验证长度计数."""
        c = MemoryCache()
        await c.set("a", 1)
        await c.set("b", 2)
        expect_equal(len(c), 2, "len(c) == 2")


class _TestJsonFileStorage:
    """JsonFileStorage 测试。."""

    @staticmethod
    async def test_round_trip() -> None:
        """验证读写往返."""
        with tempfile.TemporaryDirectory() as d:
            st = JsonFileStorage(d)
            await st.save("data", {"a": 1, "b": [1, 2]})
            loaded = await st.load("data")
            expect_equal(loaded, {"a": 1, "b": [1, 2]}, 'loaded == {"a": 1, "b": [1, 2]}')

    @staticmethod
    async def test_missing_returns_none() -> None:
        """验证不存在返回 None."""
        with tempfile.TemporaryDirectory() as d:
            st = JsonFileStorage(d)
            expect_is_none(await st.load("missing"), 'await st.load("missing") is None')


TestInMemoryOrderRepo = _TestInMemoryOrderRepo
TestInMemoryScheduleRepo = _TestInMemoryScheduleRepo
TestJsonFileStorage = _TestJsonFileStorage
TestMemoryCache = _TestMemoryCache
