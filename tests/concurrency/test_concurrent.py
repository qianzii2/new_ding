# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""并发测试: asyncio 竞态条件、幂等并发安全.

测试场景:
- 并发 claim 同一 key 恰好一个成功
- 并发 dispatch 多个 envelope
- 并发 EventBus 订阅/发布
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed


class TestConcurrentIdempotency:
    """并发幂等性: 多个协程同时 claim 同一 key."""

    @staticmethod
    async def test_concurrent_claim_single_winner() -> None:
        """并发 claim 同一 key, 恰好一个成功."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        results: list[bool] = []

        async def _claim() -> None:
            results.append(cache.claim("shared_key"))

        # 16 个协程并发 claim
        await asyncio.gather(*[_claim() for _ in range(16)])
        winners = sum(1 for r in results if r)
        assert winners == 1, f"并发 claim 应恰好一个成功, 实际 {winners}"

    @staticmethod
    async def test_concurrent_claim_different_keys() -> None:
        """并发 claim 不同 key, 全部成功."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        results: list[bool] = []

        async def _claim(i: int) -> None:
            results.append(cache.claim(f"key_{i}"))

        await asyncio.gather(*[_claim(i) for i in range(10)])
        assert all(results), "不同 key 应全部 claim 成功"

    @staticmethod
    async def test_concurrent_claim_release_reclaim() -> None:
        """claim→release→reclaim 并发安全."""
        cache = InMemoryIdempotencyCache(max_size=100, ttl_s=60)
        assert cache.claim("key1")
        cache.release("key1")

        results: list[bool] = []
        async def _reclaim() -> None:
            results.append(cache.claim("key1"))

        await asyncio.gather(*[_reclaim() for _ in range(8)])
        winners = sum(1 for r in results if r)
        assert winners == 1, "release 后并发 reclaim 应恰好一个成功"


class TestConcurrentEventBus:
    """并发 EventBus 操作."""

    @staticmethod
    async def test_concurrent_publish() -> None:
        """并发 publish 多个事件."""
        bus = EventBus()
        received: list[str] = []

        async def _handler(event: HandlerFailed) -> None:
            received.append(event.handler_name)

        bus.subscribe(HandlerFailed, _handler)

        async def _publish(name: str) -> None:
            await bus.publish(HandlerFailed(handler_name=name, error="test"))

        await asyncio.gather(*[_publish(f"h{i}") for i in range(10)])
        assert len(received) == 10

    @staticmethod
    async def test_concurrent_subscribe_unsubscribe() -> None:
        """并发订阅和取消订阅."""
        bus = EventBus()

        async def _subscribe() -> None:
            async def _h(event: HandlerFailed) -> None:
                pass
            bus.subscribe(HandlerFailed, _h)

        await asyncio.gather(*[_subscribe() for _ in range(10)])
        # 每个 handler 不同, 所以计数应为 10
        assert bus.subscriber_count(HandlerFailed) == 10


class TestConcurrentDispatch:
    """并发 dispatch 多个 envelope."""

    @staticmethod
    async def test_concurrent_envelope_dispatch() -> None:
        """多个 envelope 并发 dispatch 不互相干扰."""
        from corepkg.runtime.matching import HandlerGroup
        from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
        from corepkg.contracts.intent import send_text
        from corepkg.contracts.rule import KeywordRule
        from corepkg.contracts.envelope import Target
        from corepkg.runtime.handler import handler
        from corepkg.runtime.sender import Sender

        received: list[str] = []

        @handler(
            name="concurrent_test",
            rules=[KeywordRule("test")],
            send_to=[Target(kind="bot", name="bot1")],
            priority=10,
        )
        async def _test_handler(env: Envelope, send: Sender) -> list:
            received.append(env.text)
            return []

        from tests.conftest import _StubPeer
        from corepkg.runtime.peer import PeerRegistry

        group = HandlerGroup()
        group.add(_test_handler)
        peer = _StubPeer(name="bot1", kind="bot")
        registry = PeerRegistry()
        registry.register(peer)

        async def _dispatch(text: str) -> None:
            env = Envelope(
                text=text,
                type="test",
                source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            )
            await group.collect_intents(env, peers=registry, deps={})

        await asyncio.gather(*[_dispatch(f"test_{i}") for i in range(20)])
        assert len(received) == 20, "所有 20 个 envelope 都应被处理"