# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PeerRegistry 并发安全测试.

覆盖: 并发注册/获取/删除同一 peer 的竞态, KeyError 隔离。
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

import pytest

from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.ports import CoreChannel
from tests.unit.corepkg.asserts import expect_equal, expect_true

pytestmark = pytest.mark.concurrency


class _FakePeer(CoreChannel):
    def __init__(self, name: str = "test") -> None:
        self.name = name

    async def send_text(self, content: str, **kw: Any) -> bool:
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        return True

    async def stop(self) -> None:
        pass


# ---------------------------------------------------------------------------
# 并发注册
# ---------------------------------------------------------------------------


class TestConcurrentRegister:
    @staticmethod
    async def test_concurrent_register_same_peer_one_succeeds() -> None:
        """同一 peer 协程并发 register,只有一个成功."""
        registry = PeerRegistry()
        peer = _FakePeer("bot-a")

        async def reg() -> bool:
            await asyncio.sleep(0)
            try:
                registry.register(peer)
                return True
            except ValueError:
                return False

        results = await asyncio.gather(*(reg() for _ in range(10)))
        successes = sum(1 for r in results if r)
        expect_equal(successes, 1, "同一 peer 只能成功注册 1 次")

    @staticmethod
    async def test_concurrent_register_different_peers_all_succeed() -> None:
        """不同 peer 并发注册,全部成功."""
        registry = PeerRegistry()

        async def reg(n: int) -> bool:
            await asyncio.sleep(0)
            try:
                registry.register(_FakePeer(f"bot-{n}"))
                return True
            except ValueError:
                return False

        results = await asyncio.gather(*(reg(i) for i in range(20)))
        successes = sum(1 for r in results if r)
        expect_equal(successes, 20, "不同 peer 全部注册成功")
        expect_equal(len(registry.all()), 20, "registry 中应有 20 个 peer")


# ---------------------------------------------------------------------------
# 并发获取
# ---------------------------------------------------------------------------


class TestConcurrentGet:
    @staticmethod
    async def test_concurrent_get_existing_peer_all_succeed() -> None:
        """并发 get 已存在的 peer, 全部成功."""
        registry = PeerRegistry()
        peer = _FakePeer("bot-a")
        registry.register(peer)

        async def get() -> str:
            await asyncio.sleep(0)
            return registry.get("bot-a").name

        results = await asyncio.gather(*(get() for _ in range(50)))
        expect_equal(len(results), 50, "所有 get 协程均完成")
        expect_true(all(n == "bot-a" for n in results), "所有结果均为 bot-a")

    @staticmethod
    async def test_concurrent_get_missing_peer_all_raise() -> None:
        """并发 get 不存在的 peer, 全部抛出 KeyError."""
        registry = PeerRegistry()

        async def get() -> bool:
            await asyncio.sleep(0)
            try:
                registry.get("never-existed")
                return True
            except KeyError:
                return False

        results = await asyncio.gather(*(get() for _ in range(20)))
        expect_true(
            not any(results),
            "所有协程均应抛出 KeyError",
        )


# ---------------------------------------------------------------------------
# 并发注册+获取混合
# ---------------------------------------------------------------------------


class TestConcurrentRegisterAndGet:
    @staticmethod
    async def test_register_and_get_race() -> None:
        """一个协程注册,另一个立即 get, get 可能快也可能慢."""
        registry = PeerRegistry()
        peer = _FakePeer("new-bot")
        got_name: list[str | None] = [None]
        registered = asyncio.Event()

        async def reg() -> None:
            await asyncio.sleep(0.005)
            registry.register(peer)
            registered.set()

        async def get() -> None:
            await asyncio.sleep(0)
            try:
                got_name[0] = registry.get("new-bot").name
            except KeyError:
                got_name[0] = None

        await asyncio.gather(reg(), get())
        expect_true(
            got_name[0] in (None, "new-bot"),
            "get 结果只能是 None 或 new-bot",
        )

    @staticmethod
    async def test_concurrent_register_get_multiple() -> None:
        """20 个协程同时注册不同 peer 并互相 get."""
        registry = PeerRegistry()
        names = [f"peer-{i}" for i in range(20)]

        async def reg_get(name: str) -> str | None:
            await asyncio.sleep(0)
            registry.register(_FakePeer(name))
            try:
                return registry.get(name).name
            except KeyError:
                return None

        results = await asyncio.gather(*(reg_get(n) for n in names))
        successes = sum(1 for r in results if r is not None)
        expect_equal(successes, 20, "全部注册和获取均成功")


# ---------------------------------------------------------------------------
# 并发 all()
# ---------------------------------------------------------------------------


class TestConcurrentAll:
    @staticmethod
    async def test_concurrent_all_returns_snapshot() -> None:
        """并发调用 all() 应各自得到独立快照,互不干扰."""
        registry = PeerRegistry()
        for i in range(10):
            registry.register(_FakePeer(f"bot-{i}"))

        results = await asyncio.gather(*(asyncio.to_thread(registry.all) for _ in range(20)))
        for r in results:
            expect_equal(len(r), 10, "all() 应返回 10 个 peer 的快照")


# ---------------------------------------------------------------------------
# 并发异常隔离
# ---------------------------------------------------------------------------


class TestConcurrentErrorIsolation:
    @staticmethod
    async def test_register_raises_does_not_corrupt_registry() -> None:
        """注册失败不应破坏 registry 状态."""
        registry = PeerRegistry()
        registry.register(_FakePeer("good"))

        async def bad_reg() -> None:
            await asyncio.sleep(0)
            with contextlib.suppress(ValueError):
                registry.register(_FakePeer("good"))

        await asyncio.gather(bad_reg(), bad_reg())
        expect_equal(len(registry.all()), 1, "失败后 registry 仍应为 1 个 peer")

    @staticmethod
    async def test_get_raises_does_not_affect_others() -> None:
        """Get 失败不应影响其他 get."""
        registry = PeerRegistry()
        registry.register(_FakePeer("good"))

        async def try_get(name: str) -> bool:
            await asyncio.sleep(0)
            try:
                registry.get(name)
                return True
            except KeyError:
                return False

        results = await asyncio.gather(
            *(try_get("good") for _ in range(10)),
            *(try_get("bad") for _ in range(10)),
        )
        goods = results[:10]
        bads = results[10:]
        expect_true(all(goods), "good 的 get 全部成功")
        expect_true(not any(bads), "bad 的 get 全部失败")


__all__ = [
    "TestConcurrentAll",
    "TestConcurrentErrorIsolation",
    "TestConcurrentGet",
    "TestConcurrentRegister",
    "TestConcurrentRegisterAndGet",
]
