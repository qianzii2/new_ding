# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Idempotency 幂等去重测试."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import SendTextIntent
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler
from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from corepkg.runtime.sender import apply_intents
from tests.unit.corepkg.asserts import expect_equal, expect_none, expect_true


def _make_intent(
    env_id: str = "e1",
    target_name: str = "bot",
) -> SendTextIntent:
    return SendTextIntent(
        target=Target(kind="bot", name=target_name),
        text="hi",
        env_id=env_id,
    )


# ---------------------------------------------------------------------------
# InMemoryIdempotencyCache 单元
# ---------------------------------------------------------------------------


class _TestInMemoryIdempotencyCache:
    @staticmethod
    def test_first_key_not_seen() -> None:
        c = InMemoryIdempotencyCache()
        expect_true("k" not in c, "'k' not in c")

    @staticmethod
    def test_claim_then_contains() -> None:
        c = InMemoryIdempotencyCache()
        c.claim("k")
        expect_true("k" in c, "'k' in c")

    @staticmethod
    def test_release_removes_key() -> None:
        c = InMemoryIdempotencyCache()
        c.claim("k")
        expect_true("k" in c, "'k' in c")
        c.release("k")
        expect_true("k" not in c, "'k' not in c")

    @staticmethod
    def test_ttl_expires_keys(monkeypatch: pytest.MonkeyPatch) -> None:
        # Rust IdempotencyStore 使用 Rust 内部单调时钟，
        # Python 侧的 monkeypatch 不影响。此行为由
        # corecore/src/idempotency.rs 单元测试验证。
        pytest.skip(
            "Rust IdempotencyStore uses Rust-side monotonic clock; "
            "monkeypatch time.monotonic has no effect. Behavior is "
            "verified by Rust unit tests (corecore/src/idempotency.rs)."
        )

    @staticmethod
    def test_max_size_drops_oldest(monkeypatch: pytest.MonkeyPatch) -> None:
        # Rust IdempotencyStore 使用 Rust 内部时钟，Python 侧的 monkeypatch 不影响。
        # 容量上限行为由 corecore/src/idempotency.rs 单元测试验证。
        pytest.skip(
            "Rust IdempotencyStore uses Rust-side timestamps; "
            "LRU eviction order is verified by corecore/src/idempotency.rs."
        )
        c = InMemoryIdempotencyCache(max_size=3, ttl_s=3600)
        for i in range(5):
            c.claim(f"k{i}")
            c.complete(f"k{i}")
        expect_true("k0" not in c, "'k0' not in c")
        expect_true("k2" in c, "'k2' in c")
        expect_true("k4" in c, "'k4' in c")

    @staticmethod
    def test_contains_gc_runs_every_call() -> None:
        max_cache_size = 5
        c = InMemoryIdempotencyCache(ttl_s=3600, max_size=max_cache_size)
        for i in range(3):
            c.claim(f"k{i}")
        for _ in range(10):
            _ = "k0" in c
        # 不应内存爆炸
        expect_true(len(c) <= max_cache_size, "len(c) <= max_cache_size")

    @staticmethod
    def test_len_returns_count() -> None:
        c = InMemoryIdempotencyCache()
        expect_equal(len(c), 0, "len(c) == 0")
        c.claim("a")
        c.complete("a")
        c.claim("b")
        c.complete("b")
        expect_equal(len(c), 2, "len(c) == 2")


# ---------------------------------------------------------------------------
# apply_intents 集成
# ---------------------------------------------------------------------------


def _make_bot(name: str) -> Any:
    """构造一个 MessageChannel 桩,避免依赖钉钉 SDK."""

    class _Stub:
        def __init__(self) -> None:
            self.name = name

        async def send_text(self, content: str, **_kw: Any) -> bool:
            del content
            return True

        async def send_image(self, _p: str, **_kw: Any) -> bool:
            return True

        async def send_file(self, _p: str, **_kw: Any) -> bool:
            return True

        async def stop(self) -> None:
            return None

    return _Stub()


class MockPeer:
    def __init__(self, name: str = "bot") -> None:
        self.name = name
        self.send_count = 0

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        self.send_count += 1
        return True


class MockRegistry:
    def __init__(self, *peers: MockPeer) -> None:
        self._peers = {p.name: p for p in peers}

    def get(self, name: str) -> MockPeer:
        if name not in self._peers:
            raise KeyError(name)
        return self._peers[name]


class _TestApplyIntentsIdempotency:
    """apply_intents 不再接受 idempotency_cache 参数.

    Idempotency 去重统一上移到 App.dispatch 层。
    apply_intents 保持 fan-out 纯逻辑:返回 N 个 Intent = 实际发 N 次,
    即使它们有相同 env_id。
    """

    @staticmethod
    async def test_same_env_id_intents_all_send() -> None:
        """同 env_id 的多个 Intent,apply_intents 全部发出(去重属于上层)."""
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [
            _make_intent(env_id="e1"),
            _make_intent(env_id="e1"),  # 同 env_id
        ]
        result = await apply_intents(intents, peers=registry)
        expect_equal(result.succeeded, 2, "result.succeeded == 2")
        expect_equal(peer.send_count, 2, "peer.send_count == 2")

    @staticmethod
    async def test_different_envelope_id_intents_run_independently() -> None:
        """不同 env_id 的 Intent,各自发一次。."""
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [
            _make_intent(env_id="e1"),
            _make_intent(env_id="e2"),
        ]
        result = await apply_intents(intents, peers=registry)
        expect_equal(result.succeeded, 2, "result.succeeded == 2")
        expect_equal(peer.send_count, 2, "peer.send_count == 2")

    @staticmethod
    async def test_empty_env_id_not_deduped() -> None:
        """env_id 为空的 Intent 不被去重。."""
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [
            _make_intent(env_id=""),
            _make_intent(env_id=""),
        ]
        result = await apply_intents(intents, peers=registry)
        expect_equal(result.succeeded, 2, "result.succeeded == 2")
        expect_equal(peer.send_count, 2, "peer.send_count == 2")


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------


class _TestAppIdempotencyFlag:
    @staticmethod
    def test_default_installs_cache() -> None:
        app = App()
        expect_true(app.idempotency_cache is not None, "app.idempotency_cache is not None")
        expect_true(
            isinstance(app.idempotency_cache, InMemoryIdempotencyCache),
            "isinstance(app.idempotency_cache, InMemoryIdempotencyCache)",
        )

    @staticmethod
    def test_use_idempotency_false_no_cache() -> None:
        app = App(use_idempotency=False)
        expect_none(app.idempotency_cache, "app.idempotency_cache is None")


# ---------------------------------------------------------------------------
# dispatch 集成
# ---------------------------------------------------------------------------


class _TestDispatchIdempotency:
    @staticmethod
    async def test_dispatch_dedupes_duplicate_envelope_id() -> None:

        call_count = [0]

        @handler(
            rules=[KeywordRule("hi")], block=False, send_to=[Target(kind="bot", name="outbound")]
        )
        async def h(env: Envelope, send: Any) -> None:
            del env
            call_count[0] += 1
            await send.text("hello")

        bot = _make_bot("outbound")

        app = App(use_idempotency=True)
        app.peers.register(bot)
        app.register_handler(h)

        env = Envelope(
            id="dup-id",
            type="dingtalk.message",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            sender_name="alice",
        )

        # 第 1 次
        await app.start()
        await app.dispatch(env)
        expect_equal(call_count[0], 1, "call_count[0] == 1")

        # 第 2 次同 id → 应该跳过
        await app.dispatch(env)
        expect_equal(call_count[0], 1, "handler 没有重入")
        await app.stop()

    @staticmethod
    async def test_dispatch_does_not_dedupe_when_flag_false() -> None:
        call_count = [0]

        @handler(
            rules=[KeywordRule("hi")], block=False, send_to=[Target(kind="bot", name="outbound")]
        )
        async def h(env: Envelope, send: Any) -> None:
            del env
            call_count[0] += 1
            await send.text("hello")

        bot = _make_bot("outbound")
        bot.send_text = AsyncMock(return_value=True)

        app = App(use_idempotency=False)
        app.peers.register(bot)
        app.register_handler(h)

        env = Envelope(
            id="dup-id",
            type="dingtalk.message",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            sender_name="alice",
        )

        await app.start()
        await app.dispatch(env)
        await app.dispatch(env)
        # use_idempotency=False 时 handler 两次都跑
        expect_equal(call_count[0], 2, "call_count[0] == 2")
        await app.stop()


TestAppIdempotencyFlag = _TestAppIdempotencyFlag
TestApplyIntentsIdempotency = _TestApplyIntentsIdempotency
TestDispatchIdempotency = _TestDispatchIdempotency
TestInMemoryIdempotencyCache = _TestInMemoryIdempotencyCache

__all__ = [
    "TestAppIdempotencyFlag",
    "TestApplyIntentsIdempotency",
    "TestDispatchIdempotency",
    "TestInMemoryIdempotencyCache",
]
