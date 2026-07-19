"""infrastructure 单测:不依赖 Playwright 真实启动。"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from features.schedule.repository import InMemoryScheduleRepository
from features.order.repository import InMemoryOrderRepository
from adapters.persistence.storage import JsonFileStorage, MemoryCache


class TestInMemoryOrderRepo:
    async def test_seed_data(self) -> None:
        repo = InMemoryOrderRepository()
        o = await repo.get_by_id("12345")
        assert o is not None
        assert o.courier == "顺丰"

    async def test_save(self) -> None:
        repo = InMemoryOrderRepository()
        from features.order.model import Order
        from features.order.model import OrderStatus
        await repo.save(Order("999", OrderStatus.PAID))
        assert (await repo.get_by_id("999")).status == OrderStatus.PAID


class TestInMemoryScheduleRepo:
    async def test_swap(self) -> None:
        repo = InMemoryScheduleRepository()
        assert await repo.swap("张三", "钱七") is True
        s = await repo.get_today()
        assert "张三" not in s.oncall_staff


class TestMemoryCache:
    async def test_basic(self) -> None:
        c = MemoryCache()
        await c.set("k", 1)
        assert await c.get("k") == 1
        await c.delete("k")
        assert await c.get("k") is None

    async def test_len(self) -> None:
        c = MemoryCache()
        await c.set("a", 1)
        await c.set("b", 2)
        assert len(c) == 2


class TestJsonFileStorage:
    async def test_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            st = JsonFileStorage(d)
            await st.save("data", {"a": 1, "b": [1, 2]})
            loaded = await st.load("data")
            assert loaded == {"a": 1, "b": [1, 2]}

    async def test_missing_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            st = JsonFileStorage(d)
            assert await st.load("missing") is None