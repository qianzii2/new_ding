# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""测试 apply_intents 的 use_anyio 路径(TaskGroup).

注:本文件原位于 tests/unit/core/test_anyio_concurrency.py,迁移至 tests/concurrency/
以体现"竞态/高并发"与普通单元测试的关注点分离。导入路径与覆盖范围保持不变。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import Intent
from corepkg.runtime.sender import apply_intents
from tests.unit.corepkg.asserts import expect_equal, expect_true

pytestmark = pytest.mark.concurrency

_MAX_CONCURRENT_ELAPSED = 0.12


class MockPeer:
    def __init__(self, name: str = "bot", delay: float = 0.0) -> None:
        self.name = name
        self.delay = delay
        self.send_count = 0

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        if self.delay:
            await asyncio.sleep(self.delay)
        self.send_count += 1
        return True


class MockRegistry:
    def __init__(self, *peers: MockPeer) -> None:
        self._peers = {p.name: p for p in peers}

    def get(self, name: str) -> MockPeer:
        if name not in self._peers:
            raise KeyError(name)
        return self._peers[name]


def _intent(env_id: str = "e1") -> Intent:
    return Intent(
        kind="send_text",
        target=Target(kind="bot", name="bot"),
        payload={"text": "hi"},
        env_id=env_id,
    )


class TestApplyIntentsAsyncio:
    @staticmethod
    async def test_default_uses_asyncio_gather() -> None:
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [_intent("e1"), _intent("e2"), _intent("e3")]
        result = await apply_intents(intents, peers=registry)
        expect_equal(result.succeeded, 3, "result.succeeded == 3")
        expect_equal(peer.send_count, 3, "peer.send_count == 3")

    @staticmethod
    async def test_asyncio_path_concurrent() -> None:
        """asyncio.gather 路径:3 个 0.05s 并发执行 → 总耗时 ~0.05s 而非 0.15s。."""
        peer = MockPeer("bot", delay=0.05)
        registry = MockRegistry(peer)
        intents = [_intent(f"e{i}") for i in range(3)]

        start = asyncio.get_event_loop().time()
        await apply_intents(intents, peers=registry)
        elapsed = asyncio.get_event_loop().time() - start
        # 并发 → ~0.05s;串行 → ~0.15s
        expect_true(
            elapsed < _MAX_CONCURRENT_ELAPSED,
            f"应并发但耗时 {elapsed:.3f}s",
        )


class TestApplyIntentsTaskGroup:
    @staticmethod
    async def test_use_anyio_true_uses_task_group() -> None:
        peer = MockPeer("bot", delay=0.05)
        registry = MockRegistry(peer)
        intents = [_intent(f"e{i}") for i in range(3)]

        start = asyncio.get_event_loop().time()
        result = await apply_intents(
            intents,
            peers=registry,
            use_anyio=True,
        )
        elapsed = asyncio.get_event_loop().time() - start
        expect_equal(result.succeeded, 3, "result.succeeded == 3")
        # TaskGroup 也应并发
        expect_true(
            elapsed < _MAX_CONCURRENT_ELAPSED,
            f"TaskGroup 应并发但耗时 {elapsed:.3f}s",
        )

    @staticmethod
    async def test_use_anyio_true_matches_asyncio_path_result() -> None:
        peer_a = MockPeer("bot")
        peer_b = MockPeer("bot")
        intents = [_intent("e1")]

        r1 = await apply_intents(intents, peers=MockRegistry(peer_a))
        r2 = await apply_intents(
            intents,
            peers=MockRegistry(peer_b),
            use_anyio=True,
        )
        expect_true(r1.succeeded == r2.succeeded == 1, "r1.succeeded == r2.succeeded == 1")


__all__ = [
    "TestApplyIntentsAsyncio",
    "TestApplyIntentsTaskGroup",
]
