"""Idempotency 幂等去重测试。"""

from __future__ import annotations

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.runtime.idempotency import IdempotencyCache, InMemoryIdempotencyCache
from corepkg.contracts.intent import Intent, SendText
from corepkg.runtime.peer import BotInstance
from corepkg.runtime.sender import apply_intents
from corepkg.runtime.handler import handler
from corepkg.contracts.rule import KeywordRule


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

class TestInMemoryIdempotencyCache:
    def test_first_key_not_seen(self) -> None:
        c = InMemoryIdempotencyCache()
        assert c.is_seen("k") is False

    def test_mark_then_seen(self) -> None:
        c = InMemoryIdempotencyCache()
        c.mark("k")
        assert c.is_seen("k") is True

    def test_forget_removes_key(self) -> None:
        c = InMemoryIdempotencyCache()
        c.mark("k")
        assert c.is_seen("k") is True
        c.forget("k")
        assert c.is_seen("k") is False

    def test_ttl_expires_keys(self, monkeypatch) -> None:
        import time
        fake_time = [0.0]

        def fake_time_fn():
            return fake_time[0]

        monkeypatch.setattr(time, "time", fake_time_fn)
        c = InMemoryIdempotencyCache(ttl_s=1)
        c.mark("k")
        assert c.is_seen("k") is True
        fake_time[0] = 2.0  # 2 秒后
        assert c.is_seen("k") is False

    def test_max_size_drops_oldest(self, monkeypatch) -> None:
        import time
        fake_time = [0.0]

        def fake_time_fn():
            return fake_time[0]

        monkeypatch.setattr(time, "time", fake_time_fn)
        c = InMemoryIdempotencyCache(max_size=3, ttl_s=3600)
        for i in range(5):
            c.mark(f"k{i}")
        assert c.is_seen("k0") is False
        assert c.is_seen("k2") is True
        assert c.is_seen("k4") is True

    def test_is_seen_gc_runs_every_call(self) -> None:
        c = InMemoryIdempotencyCache(ttl_s=3600, max_size=5)
        for i in range(3):
            c.mark(f"k{i}")
        for _ in range(10):
            c.is_seen("k0")
        # 不应内存爆炸
        assert len(c) <= 5

    def test_len_returns_count(self) -> None:
        c = InMemoryIdempotencyCache()
        assert len(c) == 0
        c.mark("a")
        c.mark("b")
        assert len(c) == 2


# ---------------------------------------------------------------------------
# apply_intents 集成
# ---------------------------------------------------------------------------

class MockPeer:
    def __init__(self, name: str = "bot"):
        self.name = name
        self.send_count = 0

    async def send_text(self, content, **kw):
        self.send_count += 1
        return True


class MockRegistry:
    def __init__(self, *peers: MockPeer):
        self._peers = {p.name: p for p in peers}

    def get(self, name: str):
        if name not in self._peers:
            raise KeyError(name)
        return self._peers[name]


class TestApplyIntentsIdempotency:
    """PR-18:apply_intents 不再接受 idempotency_cache 参数。

    Idempotency 去重统一上移到 App.dispatch 层。
    apply_intents 保持 fan-out 纯逻辑:返回 N 个 Intent = 实际发 N 次,
    即使它们有相同 env_id。
    """

    async def test_same_env_id_intents_all_send(self) -> None:
        """同 env_id 的多个 Intent,apply_intents 全部发出(去重属于上层)。"""
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [
            _make_intent(env_id="e1"),
            _make_intent(env_id="e1"),   # 同 env_id
        ]
        result = await apply_intents(intents, peers=registry)
        assert result.succeeded == 2
        assert peer.send_count == 2

    async def test_different_envelope_id_intents_run_independently(self) -> None:
        """不同 env_id 的 Intent,各自发一次。"""
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [
            _make_intent(env_id="e1"),
            _make_intent(env_id="e2"),
        ]
        result = await apply_intents(intents, peers=registry)
        assert result.succeeded == 2
        assert peer.send_count == 2

    async def test_empty_env_id_not_deduped(self) -> None:
        """env_id 为空的 Intent 不被去重。"""
        peer = MockPeer("bot")
        registry = MockRegistry(peer)
        intents = [
            _make_intent(env_id=""),
            _make_intent(env_id=""),
        ]
        result = await apply_intents(intents, peers=registry)
        assert result.succeeded == 2
        assert peer.send_count == 2


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------

class TestAppIdempotencyFlag:
    def test_default_installs_cache(self) -> None:
        from app import App
        app = App()
        assert app.idempotency_cache is not None
        assert isinstance(app.idempotency_cache, InMemoryIdempotencyCache)

    def test_use_idempotency_false_no_cache(self) -> None:
        from app import App
        app = App(use_idempotency=False)
        assert app.idempotency_cache is None


# ---------------------------------------------------------------------------
# dispatch 集成
# ---------------------------------------------------------------------------

class TestDispatchIdempotency:
    async def test_dispatch_dedupes_duplicate_envelope_id(self) -> None:
        from unittest.mock import AsyncMock

        from app import App

        call_count = [0]

        @handler(rules=[KeywordRule("hi")], block=False,
                 send_to=[Target(kind="bot", name="outbound")])
        async def h(env, send):
            call_count[0] += 1
            await send.text("hello")

        bot = BotInstance(
            name="outbound", app_key="k", app_secret="s", robot_code="r",
            conversation_windows={"default": "x"},
            webhooks={"default": "https://example.com/hook"},
        )
        # mock send_text to ignore unexpected message_type kwarg
        async def fake_send(content, **kw):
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
        assert call_count[0] == 1

        # 第 2 次同 id → 应该跳过
        await app.dispatch(env)
        assert call_count[0] == 1  # handler 没重入

    async def test_dispatch_does_not_dedupe_when_flag_false(self) -> None:
        from unittest.mock import AsyncMock

        from app import App

        call_count = [0]

        @handler(rules=[KeywordRule("hi")], block=False,
                 send_to=[Target(kind="bot", name="outbound")])
        async def h(env, send):
            call_count[0] += 1
            await send.text("hello")

        bot = BotInstance(
            name="outbound", app_key="k", app_secret="s", robot_code="r",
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
        assert call_count[0] == 2


__all__ = [
    "TestInMemoryIdempotencyCache",
    "TestApplyIntentsIdempotency",
    "TestAppIdempotencyFlag",
    "TestDispatchIdempotency",
]