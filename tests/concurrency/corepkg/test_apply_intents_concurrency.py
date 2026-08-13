# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""测试 apply_intents 的并发 fan-out (统一 anyio task group)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import SendTextIntent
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


def _intent(env_id: str = "e1") -> SendTextIntent:
    return SendTextIntent(
        text="hi",
        target=Target(kind="bot", name="bot"),
        env_id=env_id,
    )


class TestApplyIntents:
    @staticmethod
    async def test_apply_intents_success() -> None:
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [_intent("e1"), _intent("e2"), _intent("e3")]
        result = await apply_intents(intents, peers=registry)
        expect_equal(result.succeeded, 3, "result.succeeded == 3")
        expect_equal(peer.send_count, 3, "peer.send_count == 3")

    @staticmethod
    async def test_fanout_concurrent() -> None:
        """3 个 0.05s 并发执行 → 总耗时 ~0.05s 而非 0.15s."""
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

    @staticmethod
    async def test_fanout_preserves_input_order() -> None:
        """_fanout_group 结果按输入顺序返回 (守护保序语义).

        并发 fan-out 若用 append 而非 index 写回, "谁先完成谁先进"会打乱顺序.
        这里用自定义 dispatch_fn 给不同 intent 注入不同延迟, 让完成顺序必然
        反序, 若实现不保序测试会失败.
        """
        from corepkg.runtime._orchestration import _fanout_group
        from corepkg.runtime.sender import RetryConfig

        # e4 最快, e0 最慢: 完成顺序是 e4,e3,e2,e1,e0 (与输入顺序相反).
        async def dispatch_fn(peer: Any, intent: Any, target: Any) -> bool:
            del peer, target
            idx = int(intent.env_id[1:])
            await asyncio.sleep(0.05 - idx * 0.01)
            return True

        intents = [_intent(f"e{i}") for i in range(5)]
        results = await _fanout_group(
            intents,
            target_name="bot",
            peer=None,
            breaker=None,
            cfg=RetryConfig(max_attempts=1),
            dispatch_fn=dispatch_fn,
        )
        order = [r.intent.env_id for r in results]
        expect_equal(
            order,
            ["e0", "e1", "e2", "e3", "e4"],
            "fan-out 结果顺序应等于输入顺序",
        )


__all__ = [
    "TestApplyIntents",
]
