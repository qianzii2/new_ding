"""apply_intents use_anyio 路径(TaskGroup)的测试。"""

from __future__ import annotations

import asyncio
from typing import Any

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import Intent
from corepkg.runtime.sender import apply_intents


class MockPeer:
    def __init__(self, name: str = "bot", delay: float = 0.0):
        self.name = name
        self.delay = delay
        self.send_count = 0

    async def send_text(self, content: str, **kw: Any) -> bool:
        if self.delay:
            await asyncio.sleep(self.delay)
        self.send_count += 1
        return True


class MockRegistry:
    def __init__(self, *peers: MockPeer):
        self._peers = {p.name: p for p in peers}

    def get(self, name: str):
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
    async def test_default_uses_asyncio_gather(self) -> None:
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [_intent("e1"), _intent("e2"), _intent("e3")]
        result = await apply_intents(intents, peers=registry)
        assert result.succeeded == 3
        assert peer.send_count == 3

    async def test_asyncio_path_concurrent(self) -> None:
        """asyncio.gather 路径:3 个 0.05s 并发执行 → 总耗时 ~0.05s 而非 0.15s。"""
        peer = MockPeer("bot", delay=0.05)
        registry = MockRegistry(peer)
        intents = [_intent(f"e{i}") for i in range(3)]

        start = asyncio.get_event_loop().time()
        await apply_intents(intents, peers=registry)
        elapsed = asyncio.get_event_loop().time() - start
        # 并发 → ~0.05s;串行 → ~0.15s
        assert elapsed < 0.12, f"应并发但耗时 {elapsed:.3f}s"


class TestApplyIntentsTaskGroup:
    async def test_use_anyio_true_uses_task_group(self) -> None:
        peer = MockPeer("bot", delay=0.05)
        registry = MockRegistry(peer)
        intents = [_intent(f"e{i}") for i in range(3)]

        start = asyncio.get_event_loop().time()
        result = await apply_intents(
            intents, peers=registry, use_anyio=True,
        )
        elapsed = asyncio.get_event_loop().time() - start
        assert result.succeeded == 3
        # TaskGroup 也应并发
        assert elapsed < 0.12, f"TaskGroup 应并发但耗时 {elapsed:.3f}s"

    async def test_use_anyio_true_matches_asyncio_path_result(self) -> None:
        peer_a = MockPeer("bot")
        peer_b = MockPeer("bot")
        intents = [_intent("e1")]

        r1 = await apply_intents(intents, peers=MockRegistry(peer_a))
        r2 = await apply_intents(
            intents, peers=MockRegistry(peer_b), use_anyio=True,
        )
        assert r1.succeeded == r2.succeeded == 1


__all__ = [
    "TestApplyIntentsAsyncio",
    "TestApplyIntentsTaskGroup",
]