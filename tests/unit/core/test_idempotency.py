# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Idempotency 幂等去重测试。."""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any
from unittest.mock import AsyncMock

import pytest

from tests.unit.core.asserts import expect_equal, expect_none, expect_true

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import Intent
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler
from corepkg.runtime.idempotency import InMemoryIdempotencyCache
from corepkg.runtime.peer import BotInstance
from corepkg.runtime.sender import apply_intents


def _make_intent(
    kind: str = "send_text",
    env_id: str = "e1",
    target_name: str = "bot",
) -> Intent:
    return Intent(
        kind=kind,
        target=Target(kind="bot", name=target_name),
        payload={"text": "hi"},
        env_id=env_id,
    )


# ---------------------------------------------------------------------------
# InMemoryIdempotencyCache 单元
# ---------------------------------------------------------------------------


class _TestInMemoryIdempotencyCache:
    @staticmethod
    def test_first_key_not_seen() -> None:
        c = InMemoryIdempotencyCache()
        expect_true(not c.is_seen("k"), "not c.is_seen('k')")

    @staticmethod
    def test_mark_then_seen() -> None:
        c = InMemoryIdempotencyCache()
        c.mark("k")
        expect_true(c.is_seen("k"), "c.is_seen('k')")

    @staticmethod
    def test_forget_removes_key() -> None:
        c = InMemoryIdempotencyCache()
        c.mark("k")
        expect_true(c.is_seen("k"), "c.is_seen('k')")
        c.forget("k")
        expect_true(not c.is_seen("k"), "not c.is_seen('k')")

    @staticmethod
    def test_ttl_expires_keys(monkeypatch: pytest.MonkeyPatch) -> None:
        fake_time = [0.0]

        def fake_time_fn() -> float:
            return fake_time[0]

        monkeypatch.setattr(time, "time", fake_time_fn)
        c = InMemoryIdempotencyCache(ttl_s=1)
        c.mark("k")
        expect_true(c.is_seen("k"), "c.is_seen('k')")
        fake_time[0] = 2.0  # 2 秒后
        expect_true(not c.is_seen("k"), "not c.is_seen('k')")

    @staticmethod
    def test_max_size_drops_oldest(monkeypatch: pytest.MonkeyPatch) -> None:
        fake_time = [0.0]

        def fake_time_fn() -> float:
            return fake_time[0]

        monkeypatch.setattr(time, "time", fake_time_fn)
        c = InMemoryIdempotencyCache(max_size=3, ttl_s=3600)
        for i in range(5):
            c.mark(f"k{i}")
        expect_true(not c.is_seen("k0"), "not c.is_seen('k0')")
        expect_true(c.is_seen("k2"), "c.is_seen('k2')")
        expect_true(c.is_seen("k4"), "c.is_seen('k4')")

    @staticmethod
    def test_is_seen_gc_runs_every_call() -> None:
        max_cache_size = 5
        c = InMemoryIdempotencyCache(ttl_s=3600, max_size=max_cache_size)
        for i in range(3):
            c.mark(f"k{i}")
        for _ in range(10):
            c.is_seen("k0")
        # 不应内存爆炸
        expect_true(len(c) <= max_cache_size, "len(c) <= max_cache_size")

    @staticmethod
    def test_len_returns_count() -> None:
        c = InMemoryIdempotencyCache()
        expect_equal(len(c), 0, "len(c) == 0")
        c.mark("a")
        c.mark("b")
        expect_equal(len(c), 2, "len(c) == 2")


# ---------------------------------------------------------------------------
# apply_intents 集成
# ---------------------------------------------------------------------------


class MockPeer:
    def __init__(self, name: str = "bot") -> None:
        self.name = name
        self.send_count = 0

    async def send_text(self, content: str, **kw: Any) -> bool:
        del content, kw
        await asyncio.sleep(0)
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
    """PR-18:apply_intents 不再接受 idempotency_cache 参数。.

    Idempotency 去重统一上移到 App.dispatch 层。
    apply_intents 保持 fan-out 纯逻辑:返回 N 个 Intent = 实际发 N 次,
    即使它们有相同 env_id。
    """

    @staticmethod
    async def test_same_env_id_intents_all_send() -> None:
        """同 env_id 的多个 Intent,apply_intents 全部发出(去重属于上层)。."""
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

        bot = BotInstance(
            name="outbound",
            app_key="k",
            app_secret=uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={"default": "x"},
            webhooks={"default": "https://example.com/hook"},
        )
        # mock send_text to ignore unexpected message_type kwarg

        async def fake_send(content: str, **kw: Any) -> bool:
            del content, kw
            await asyncio.sleep(0)
            return True

        bot.send_text = fake_send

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
        await app.dispatch(env)
        expect_equal(call_count[0], 1, "call_count[0] == 1")

        # 第 2 次同 id → 应该跳过
        await app.dispatch(env)
        expect_equal(call_count[0], 1, "handler 没有重入")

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

        bot = BotInstance(
            name="outbound",
            app_key="k",
            app_secret=uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={"default": "x"},
            webhooks={"default": "https://example.com/hook"},
        )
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

        await app.dispatch(env)
        await app.dispatch(env)
        # use_idempotency=False 时 handler 两次都跑
        expect_equal(call_count[0], 2, "call_count[0] == 2")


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
