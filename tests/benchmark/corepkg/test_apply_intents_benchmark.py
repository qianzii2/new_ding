# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""apply_intents 吞吐基准测试.

覆盖: 100/1000 intents 时 asyncio vs anyio 吞吐对比。
"""

from __future__ import annotations

from typing import Any

import pytest

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import SendTextIntent
from corepkg.runtime.sender import apply_intents

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]


class _FakePeer:
    def __init__(self, name: str = "bot") -> None:
        self.name = name
        self.count = 0

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        self.count += 1
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        del path_or_url, kw
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        del path, kw
        return True

    async def stop(self) -> None:
        pass


class _FakeRegistry:
    def __init__(self, *peers: _FakePeer) -> None:
        self._peers = {p.name: p for p in peers}

    def get(self, name: str) -> _FakePeer:
        return self._peers[name]


def _intents(n: int, name: str = "bot") -> list[SendTextIntent]:
    return [
        SendTextIntent(
            text=f"hi{i}",
            target=Target(kind="bot", name=name),
            env_id=f"e{i}",
        )
        for i in range(n)
    ]


class TestApplyIntentsBenchmark:
    @staticmethod
    async def test_100_intents_asyncio(benchmark) -> None:
        peer = _FakePeer("bot")
        registry = _FakeRegistry(peer)
        intents = _intents(100)
        result = await benchmark(apply_intents, intents, peers=registry)
        assert result.succeeded == 100

    @staticmethod
    async def test_1000_intents_asyncio(benchmark) -> None:
        peer = _FakePeer("bot")
        registry = _FakeRegistry(peer)
        intents = _intents(1000)
        result = await benchmark(apply_intents, intents, peers=registry)
        assert result.succeeded == 1000

    @staticmethod
    async def test_100_intents_anyio(benchmark) -> None:
        peer = _FakePeer("bot")
        registry = _FakeRegistry(peer)
        intents = _intents(100)
        result = await benchmark(apply_intents, intents, peers=registry, use_anyio=True)
        assert result.succeeded == 100

    @staticmethod
    async def test_1000_intents_anyio(benchmark) -> None:
        peer = _FakePeer("bot")
        registry = _FakeRegistry(peer)
        intents = _intents(1000)
        result = await benchmark(apply_intents, intents, peers=registry, use_anyio=True)
        assert result.succeeded == 1000

    @staticmethod
    async def test_multi_peer_fanout(benchmark) -> None:
        p1 = _FakePeer("bot1")
        p2 = _FakePeer("bot2")
        registry = _FakeRegistry(p1, p2)
        intents = _intents(100, "bot1") + _intents(100, "bot2")
        result = await benchmark(apply_intents, intents, peers=registry)
        assert result.succeeded == 200


__all__ = [
    "TestApplyIntentsBenchmark",
]
