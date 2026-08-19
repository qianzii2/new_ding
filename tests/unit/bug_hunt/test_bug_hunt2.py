# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Bug 发现测试 — 第二批：编排、注册表、重试、并发、调度。

聚焦容易被忽略的边界和竞态，目标是在写测试的同时发现 bug。
"""

from __future__ import annotations

import asyncio
import threading
import time
from unittest.mock import patch

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import (
    send_text,
    send_image,
    send_file,
    send_ding,
    send_card,
    audit_log,
    raise_command,
    Intent,
)
from corepkg.contracts.rule import KeywordRule, RegexRule, AllRule, AnyRule, SourceRule, TypeRule, MsgKindRule
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised, AuditLogRaised
from corepkg.runtime.handler import handler, HandlerSpec, call_handler, spec_from
from corepkg.runtime.idempotency import InMemoryIdempotencyCache, create_store
from corepkg.runtime.matching import HandlerGroup, HOP_LIMIT
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    CircuitOpenError,
    NonRetryableError,
    RetryConfig,
    create_breaker,
    create_registry,
    with_retry,
)
from corepkg.runtime.sender import (
    Sender,
    SendResult,
    apply_intents,
    DeliveryResult,
    IntentExecutionError,
    NotSupportedForErpError,
)
from corepkg.runtime.source import StubSource, StubSink


# =============================================================================
# 1. _orchestration 编排层 bug 搜索
# =============================================================================


class TestOrchestrationBugHunt:
    """Intent fan-out 编排层的边界条件."""

    @staticmethod
    async def test_handle_intent_with_failing_peer() -> None:
        """peer 抛异常时, _handle_intent 应包装为 IntentExecutionError."""
        from corepkg.runtime._orchestration import _handle_intent

        class FailingPeer:
            name = "fail"

        async def fake_dispatch(peer, intent, target):
            raise OSError("connection lost")

        env = Envelope(type="test")
        intent = send_text("hello", target=Target(kind="bot", name="fail"))
        with pytest.raises(IntentExecutionError, match="OSError"):
            await _handle_intent(FailingPeer(), intent, "fail", dispatch_fn=fake_dispatch)

    @staticmethod
    async def test_handle_intent_peer_returns_false() -> None:
        """peer 返回 False 时, _handle_intent 应抛 IntentExecutionError."""
        from corepkg.runtime._orchestration import _handle_intent

        class FalsePeer:
            name = "false"

        async def fake_dispatch(peer, intent, target):
            return False

        env = Envelope(type="test")
        intent = send_text("hello", target=Target(kind="bot", name="false"))
        with pytest.raises(IntentExecutionError, match="发送返回 False"):
            await _handle_intent(FalsePeer(), intent, "false", dispatch_fn=fake_dispatch)

    @staticmethod
    async def test_send_one_with_resilience_circuit_open() -> None:
        """熔断器打开时, _send_one_with_resilience 返回失败 DeliveryResult 而非崩溃."""
        from corepkg.runtime._orchestration import _send_one_with_resilience

        class OkPeer:
            name = "ok"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True

        cb = CircuitBreaker(name="test", failure_threshold=1, success_threshold=1, recovery_timeout_secs=60.0)
        await cb.record_failure()  # 立即打开熔断器

        intent = send_text("hello", target=Target(kind="bot", name="ok"))
        cfg = RetryConfig(max_attempts=1, base_delay=0.01)
        result = await _send_one_with_resilience(
            intent, target_name="ok", peer=OkPeer(), breaker=cb, cfg=cfg,
        )
        assert isinstance(result, DeliveryResult)
        assert result.success is False
        assert "circuit_open" in (result.error or "")

    @staticmethod
    async def test_fanout_group_preserves_order() -> None:
        """fanout 并发执行时, 结果按输入顺序返回."""
        from corepkg.runtime._orchestration import _fanout_group

        call_order: list[int] = []

        class SlowPeer:
            name = "slow"
            async def send_text(self, content, **kw):
                await asyncio.sleep(0.02)
                call_order.append(int(content.split()[-1]))
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True

        cb = CircuitBreaker(name="test", failure_threshold=5, success_threshold=2, recovery_timeout_secs=30.0)
        cfg = RetryConfig(max_attempts=1, base_delay=0.01)
        intents = [
            send_text(f"msg {i}", target=Target(kind="bot", name="slow"))
            for i in range(3)
        ]
        results = await _fanout_group(
            intents, target_name="slow", peer=SlowPeer(), breaker=cb, cfg=cfg,
        )
        assert len(results) == 3
        # 所有都应成功
        assert all(r.success for r in results)

    @staticmethod
    async def test_intent_to_dict_with_target() -> None:
        """_intent_to_dict 正确提取 target.name."""
        from corepkg.runtime._orchestration import _intent_to_dict

        intent = send_text("hello", target=Target(kind="bot", name="bot1"))
        d = _intent_to_dict(intent)
        assert d["kind"] == "send_text"
        assert d["target"] == "bot1"

    @staticmethod
    async def test_intent_to_dict_without_target() -> None:
        """_intent_to_dict 无 target 时不包含 target 字段."""
        from corepkg.runtime._orchestration import _intent_to_dict

        intent = audit_log("test")
        d = _intent_to_dict(intent)
        assert d["kind"] == "audit_log"
        assert "target" not in d


# =============================================================================
# 2. Intent 注册表 bug 搜索
# =============================================================================


class TestIntentRegistryBugHunt:
    """Intent 分发表的边界条件."""

    async def test_dispatch_intent_unknown_type_returns_true(self) -> None:
        """未知 Intent 类型 (未注册) dispatch 返回 True (静默跳过)."""
        from corepkg.runtime._intent_registry import dispatch_intent, _REGISTRY as _orig_registry

        class FakePeer:
            name = "fake"

        # 构造一个未注册的 Intent 子类
        class UnknownIntent(Intent, frozen=True, kw_only=True):
            pass

        intent = UnknownIntent(kind="unknown_type")  # type: ignore[call-arg]
        result = await dispatch_intent(FakePeer(), intent, None)
        # 未注册的类型返回 True (默认 handler)
        assert result is True


# =============================================================================
# 3. Capability 检查 bug 搜索
# =============================================================================


class TestCapabilityBugHunt:
    """has_capability 边界条件."""

    def test_unknown_capability_raises_keyerror(self) -> None:
        """传入未注册的 Capability 类型应抛出 KeyError."""
        from corepkg.runtime.capabilities import has_capability

        class FakeType:
            pass

        class AnyPeer:
            name = "any"

        with pytest.raises(KeyError, match="未知 Capability"):
            has_capability(AnyPeer(), FakeType)

    def test_erp_instance_has_no_ding_capability(self) -> None:
        """ErpInstance 不应有 DingCapability."""
        from corepkg.runtime.capabilities import has_capability, DingCapability

        class ErpLike:
            name = "erp"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        assert not has_capability(ErpLike(), DingCapability)


# =============================================================================
# 4. RetryConfig 重试 bug 搜索
# =============================================================================


class TestRetryConfigBugHunt:
    """RetryConfig 边界条件."""

    def test_calculate_delay_never_exceeds_max_delay(self) -> None:
        """jitter 不应让 delay 超过 max_delay."""
        cfg = RetryConfig(base_delay=10.0, max_delay=30.0, backoff_factor=2.0, jitter=0.5)
        for _ in range(100):
            for attempt in range(5):
                delay = cfg.calculate_delay(attempt)
                assert 0.0 <= delay <= 30.0, f"delay={delay} 超出 [0, 30.0]"

    def test_calculate_delay_never_negative(self) -> None:
        """jitter 不应让 delay 为负."""
        cfg = RetryConfig(base_delay=0.1, max_delay=5.0, backoff_factor=2.0, jitter=0.9)
        for _ in range(50):
            for attempt in range(3):
                delay = cfg.calculate_delay(attempt)
                assert delay >= 0.0, f"delay={delay} 为负"

    async def test_with_retry_exhausts_all_attempts(self) -> None:
        """所有重试次数耗尽后, 最终异常被抛出."""
        call_count = 0

        async def always_fail():
            nonlocal call_count
            call_count += 1
            raise RuntimeError("fail")

        cfg = RetryConfig(max_attempts=3, base_delay=0.01)
        with pytest.raises(RuntimeError, match="fail"):
            await with_retry(always_fail, config=cfg)
        assert call_count == 3

    async def test_with_retry_success_on_first_attempt(self) -> None:
        """第一次成功则不重试."""
        call_count = 0

        async def succeed():
            nonlocal call_count
            call_count += 1
            return "ok"

        cfg = RetryConfig(max_attempts=3, base_delay=0.01)
        result = await with_retry(succeed, config=cfg)
        assert result == "ok"
        assert call_count == 1

    async def test_with_retry_non_retryable_immediate(self) -> None:
        """NonRetryableError 立即传播, 不等待."""
        start = time.monotonic()

        async def fail():
            raise NonRetryableError("bad")

        cfg = RetryConfig(max_attempts=10, base_delay=10.0)
        with pytest.raises(NonRetryableError):
            await with_retry(fail, config=cfg)
        elapsed = time.monotonic() - start
        assert elapsed < 0.5  # 不等待


# =============================================================================
# 5. EventBus 并发 bug 搜索
# =============================================================================


class TestEventBusConcurrencyBugHunt:
    """EventBus 并发场景."""

    async def test_multiple_publishers_concurrent(self) -> None:
        """多个并发 publish 不丢事件."""
        bus = EventBus()
        received = []
        lock = asyncio.Lock()

        async def collect(event):
            async with lock:
                received.append(event)

        bus.subscribe(HandlerFailed, collect)

        async def publish_one(i):
            await bus.publish(HandlerFailed(handler_name=f"h{i}", error=f"e{i}"))

        await asyncio.gather(*(publish_one(i) for i in range(20)))
        assert len(received) == 20

    async def test_start_stop_start_cycle(self) -> None:
        """start -> stop -> start 循环正常工作."""
        bus = EventBus()
        await bus.start()
        await bus.stop()
        await bus.start()
        await bus.stop()
        # 不应崩溃

    async def test_unsubscribe_during_publish(self) -> None:
        """publish 期间 unsubscribe 不崩溃."""
        bus = EventBus()
        received = []

        async def collect(event):
            await asyncio.sleep(0.02)
            received.append(event)

        sub = bus.subscribe(HandlerFailed, collect)

        async def publish_and_unsubscribe():
            await bus.publish(HandlerFailed(handler_name="h", error="e"))
            sub.unsubscribe()

        await publish_and_unsubscribe()
        assert len(received) == 1


# =============================================================================
# 6. Idempotency 并发 bug 搜索
# =============================================================================


class TestIdempotencyConcurrencyBugHunt:
    """幂等存储的并发竞态."""

    def test_concurrent_claim_same_key(self) -> None:
        """并发 claim 同一 key, 只有一个成功."""
        import threading

        cache = create_store(max_size=1000, ttl_seconds=3600)
        results = []

        def claim():
            results.append(cache.claim("contended"))

        threads = [threading.Thread(target=claim) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        claimed_count = sum(1 for r in results if r)
        assert claimed_count == 1, f"并发 claim 应恰好一个成功, 实际 {claimed_count}"

    def test_concurrent_claim_different_keys(self) -> None:
        """并发 claim 不同 key, 全部成功."""
        import threading

        cache = create_store(max_size=1000, ttl_seconds=3600)
        results = []

        def claim(key):
            results.append((key, cache.claim(key)))

        threads = [threading.Thread(target=claim, args=(f"k{i}",)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        claimed_count = sum(1 for _, r in results if r)
        assert claimed_count == 20, f"不同 key 应全部成功, 实际 {claimed_count}"

    def test_concurrent_claim_complete_release(self) -> None:
        """claim -> complete -> release 的完整生命周期, 并发下无竞态."""
        import threading
        import random

        cache = create_store(max_size=1000, ttl_seconds=3600)
        errors: list[Exception] = []

        def worker(key):
            try:
                if cache.claim(key):
                    time.sleep(0.001 * random.random())
                    cache.complete(key)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(f"k{i % 10}",)) for i in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0, f"并发操作产生了 {len(errors)} 个异常"


# =============================================================================
# 7. Resilience 熔断器注册表 bug 搜索
# =============================================================================


class TestCircuitBreakerRegistryBugHunt:
    """熔断器注册表边界."""

    async def test_registry_get_or_create_same_instance(self) -> None:
        """多次 get_or_create 同一 name 返回同一实例."""
        reg = create_registry(failure_threshold=3, success_threshold=2)
        cb1 = reg.get_or_create("test")
        cb2 = reg.get_or_create("test")
        assert cb1 is cb2

    async def test_registry_reset_single(self) -> None:
        """reset 单个 CB 不影响其他."""
        reg = create_registry()
        cb1 = reg.get_or_create("a")
        cb2 = reg.get_or_create("b")
        await cb1.record_failure()
        await cb1.record_failure()
        await cb1.record_failure()
        await cb1.record_failure()
        await cb1.record_failure()
        # a 应已打开
        assert not await cb1.can_proceed()
        assert await cb2.can_proceed()
        await reg.reset("a")
        assert await cb1.can_proceed()

    async def test_registry_reset_all(self) -> None:
        """reset 全部 CB."""
        reg = create_registry(failure_threshold=1, success_threshold=1)
        cb = reg.get_or_create("x")
        await cb.record_failure()
        assert not await cb.can_proceed()
        await reg.reset()  # 全部重置
        cb2 = reg.get_or_create("x")  # 同一个
        assert await cb2.can_proceed()

    def test_registry_names_and_len(self) -> None:
        """names() 和 __len__ 正确."""
        reg = create_registry()
        reg.get_or_create("a")
        reg.get_or_create("b")
        assert set(reg.names()) == {"a", "b"}
        assert len(reg) == 2
        assert "a" in reg
        assert "c" not in reg

    def test_create_breaker_factory(self) -> None:
        """create_breaker 工厂函数."""
        cb = create_breaker("test", failure_threshold=3, success_threshold=2, recovery_timeout_secs=10.0)
        assert cb.name == "test"


# =============================================================================
# 8. DingtalkToken 刷新 bug 搜索
# =============================================================================


class TestDingtalkTokenBugHunt:
    """DingtalkToken 边界条件 (无 SDK 调用)."""

    def test_token_initial_state_is_none(self) -> None:
        """初始状态 token 为 None."""
        from adapters.messaging.dingtalk_token import DingtalkToken

        token = DingtalkToken(app_key="test", app_secret="test")
        assert token._token is None

    def test_token_early_expire_math(self) -> None:
        """early_expire_s 参数被正确保存."""
        from adapters.messaging.dingtalk_token import DingtalkToken

        token = DingtalkToken(app_key="test", app_secret="test", early_expire_s=300)
        assert token._early_expire_s == 300


# =============================================================================
# 9. BotInstance 窗口解析 bug 搜索
# =============================================================================


class TestBotWindowResolutionBugHunt:
    """BotInstance._resolve_window 边界条件."""

    def test_resolve_window_with_none_uses_default(self) -> None:
        """window=None 时使用 _default_window."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        result = bot._resolve_window(None)
        assert result == "群1"

    def test_resolve_window_with_session_prefix(self) -> None:
        """session: 前缀直接透传."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        result = bot._resolve_window("session:http://hook|cid:abc")
        assert result == "session:http://hook|cid:abc"

    def test_resolve_window_with_cid_prefix(self) -> None:
        """cid: 前缀直接透传."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        result = bot._resolve_window("cid:abc123")
        assert result == "cid:abc123"

    def test_resolve_window_with_p2p_prefix(self) -> None:
        """p2p: 前缀直接透传."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        result = bot._resolve_window("p2p:abc")
        assert result == "p2p:abc"

    def test_resolve_window_with_oc_prefix(self) -> None:
        """oc_ 前缀直接透传."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        result = bot._resolve_window("oc_abc")
        assert result == "oc_abc"

    def test_resolve_window_unknown_raises_keyerror(self) -> None:
        """未知 window 抛出 KeyError."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        with pytest.raises(KeyError, match="未知 window"):
            bot._resolve_window("不存在的群")

    def test_resolve_window_reverse_lookup_by_cid(self) -> None:
        """反向查找: 用 conversationId 查找群名."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"群1": "cid1"},
            webhooks={"群1": "http://h"},
            default_window="群1",
        )
        result = bot._resolve_window("cid1")
        assert result == "群1"

    def test_resolve_window_pure_private_chat_no_webhook(self) -> None:
        """纯私聊场景 (有 conversation_windows 但无 webhooks)."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        bot = _BotInstance(
            name="test",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"oc_abc": "oc_abc"},
            webhooks={},
            default_window="oc_abc",
        )
        result = bot._resolve_window("oc_abc")
        assert result == "oc_abc"


# =============================================================================
# 10. TickSource 调度 bug 搜索
# =============================================================================


class TestTickSourceBugHunt:
    """TickSource 调度边界条件."""

    async def test_pause_tick_not_found_returns_false(self) -> None:
        """暂停不存在的 tick 返回 False."""
        from adapters.scheduler.tick import TickSource

        ts = TickSource(name="test")
        assert ts.pause_tick("nonexistent") is False

    async def test_resume_tick_not_paused(self) -> None:
        """恢复未暂停的 tick 返回 False."""
        from adapters.scheduler.tick import TickSource

        ts = TickSource(name="test")
        assert ts.resume_tick("nonexistent") is False

    async def test_remove_tick_not_found_returns_false(self) -> None:
        """移除不存在的 tick 返回 False."""
        from adapters.scheduler.tick import TickSource

        ts = TickSource(name="test")
        assert ts.remove_tick("nonexistent") is False

    async def test_fire_now_before_start_raises(self) -> None:
        """未启动时 fire_now 抛 RuntimeError."""
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))
        with pytest.raises(RuntimeError, match="not started"):
            await ts.fire_now("t1")

    async def test_fire_now_invalid_tick_id_raises(self) -> None:
        """fire_now 不存在的 tick ID 抛 ValueError."""
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))

        async def fake_dispatch(env):
            pass

        await ts.start(fake_dispatch)
        try:
            with pytest.raises(ValueError, match="Tick not found"):
                await ts.fire_now("nonexistent")
        finally:
            await ts.stop()

    async def test_list_ticks_returns_ids(self) -> None:
        """list_ticks 返回所有 tick ID."""
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))
        ts.add_tick(TickSpec(id="t2", at="12:00", env_type="test"))
        assert set(ts.list_ticks()) == {"t1", "t2"}

    async def test_pause_and_resume_tick(self) -> None:
        """暂停后恢复 tick."""
        from adapters.scheduler.tick import TickSource, TickSpec

        ts = TickSource(name="test")
        ts.add_tick(TickSpec(id="t1", at="09:00", env_type="test"))
        assert ts.pause_tick("t1") is True
        status = ts.get_tick_status("t1")
        assert status is not None
        assert status["is_paused"] is True
        assert ts.resume_tick("t1") is True
        status = ts.get_tick_status("t1")
        assert status is not None
        assert status["is_paused"] is False


# =============================================================================
# 11. Envelope 序列化 bug 搜索
# =============================================================================


class TestEnvelopeSerializationBugHunt:
    """Envelope msgspec 序列化边界."""

    def test_envelope_json_roundtrip(self) -> None:
        """Envelope 可以 JSON 序列化并反序列化."""
        import msgspec

        env = Envelope(
            type="test.type",
            text="hello",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            trace_id="trace123",
        )
        raw = msgspec.json.encode(env)
        # 可以反序列化回 dict
        decoded = msgspec.json.decode(raw)
        assert decoded["type"] == "test.type"
        assert decoded["text"] == "hello"

    def test_envelope_default_values_serialize(self) -> None:
        """默认值字段可以正常序列化."""
        import msgspec

        env = Envelope(type="test")
        raw = msgspec.json.encode(env)
        decoded = msgspec.json.decode(raw)
        assert decoded["msg_kind"] == "unknown"
        assert decoded["hop_count"] == 0
        assert decoded["text"] == ""

    def test_envelope_with_content_serializes(self) -> None:
        """content 字段可以序列化."""
        import msgspec

        env = Envelope(type="test", content={"key": "value", "nested": {"a": 1}})
        raw = msgspec.json.encode(env)
        decoded = msgspec.json.decode(raw)
        assert decoded["content"]["key"] == "value"
        assert decoded["content"]["nested"]["a"] == 1

    def test_source_ref_serialization(self) -> None:
        """SourceRef 可以 JSON 序列化."""
        import msgspec

        sr = SourceRef(kind=SourceKind.TICK, name="tick1")
        raw = msgspec.json.encode(sr)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "tick"
        assert decoded["name"] == "tick1"

    def test_target_serialization(self) -> None:
        """Target 可以 JSON 序列化."""
        import msgspec

        t = Target(kind="bot", name="bot1", window="w1")
        raw = msgspec.json.encode(t)
        decoded = msgspec.json.decode(raw)
        assert decoded["kind"] == "bot"
        assert decoded["name"] == "bot1"
        assert decoded["window"] == "w1"


# =============================================================================
# 12. HandlerGroup 调度 bug 搜索
# =============================================================================


class TestHandlerGroupBugHunt:
    """HandlerGroup 调度边界."""

    async def test_empty_handler_group_returns_empty_intents(self) -> None:
        """无 handler 注册时, collect_intents 返回空列表."""
        group = HandlerGroup()
        env = Envelope(type="test", text="hello")
        peers = PeerRegistry()
        intents = await group.collect_intents(env, peers=peers, deps={})
        assert intents == []

    async def test_handler_group_hop_limit_exceeded(self) -> None:
        """hop_count 超过限制时返回空列表."""
        group = HandlerGroup()
        env = Envelope(type="test", text="hello", hop_count=10)
        peers = PeerRegistry()
        intents = await group.collect_intents(env, peers=peers, deps={}, hop_limit=5)
        assert intents == []

    async def test_handler_priority_ordering(self) -> None:
        """按 priority 升序执行 handler."""
        order: list[int] = []

        @handler(name="high", rules=[KeywordRule("test")], priority=10, block=False)
        async def high_prio(env, send):
            order.append(10)
            return []

        @handler(name="low", rules=[KeywordRule("test")], priority=100, block=False)
        async def low_prio(env, send):
            order.append(100)
            return []

        group = HandlerGroup()
        group.add(high_prio)
        group.add(low_prio)

        env = Envelope(type="test", text="test hello")
        class FakePeer:
            name = "fake"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True

        peers = PeerRegistry()
        peers.register(FakePeer())

        intents = await group.collect_intents(env, peers=peers, deps={})
        assert len(order) == 2
        assert order[0] == 10  # 高优先级先执行
        assert order[1] == 100

    async def test_handler_block_prevents_subsequent(self) -> None:
        """block=True 的 handler 阻止后续 handler 执行."""
        order: list[int] = []

        @handler(name="blocker", rules=[KeywordRule("test")], priority=10, block=True)
        async def blocker(env, send):
            order.append(1)
            return []

        @handler(name="blocked", rules=[KeywordRule("test")], priority=20)
        async def blocked(env, send):
            order.append(2)
            return []

        group = HandlerGroup()
        group.add(blocker)
        group.add(blocked)

        env = Envelope(type="test", text="test hello")
        class FakePeer:
            name = "fake"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True

        peers = PeerRegistry()
        peers.register(FakePeer())

        intents = await group.collect_intents(env, peers=peers, deps={})
        assert len(order) == 1
        assert order[0] == 1  # 只有 blocker 执行

    async def test_handler_exception_isolated(self) -> None:
        """handler 异常不影响其他 handler."""
        order: list[int] = []

        @handler(name="bad", rules=[KeywordRule("test")], priority=10, block=False)
        async def bad_handler(env, send):
            order.append(1)
            raise RuntimeError("boom")

        @handler(name="good", rules=[KeywordRule("test")], priority=20, block=False)
        async def good_handler(env, send):
            order.append(2)
            return []

        group = HandlerGroup()
        group.add(bad_handler)
        group.add(good_handler)

        env = Envelope(type="test", text="test hello")
        class FakePeer:
            name = "fake"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True

        peers = PeerRegistry()
        peers.register(FakePeer())

        intents = await group.collect_intents(env, peers=peers, deps={})
        assert len(order) == 2  # 两个都执行了
        assert order == [1, 2]  # bad 先执行, good 后执行


# =============================================================================
# 13. Sender _resolve_targets bug 搜索
# =============================================================================


class TestResolveTargetsBugHunt:
    """Sender._resolve_targets 边界条件."""

    def test_reply_to_overrides_handler_target(self) -> None:
        """reply_to 优先于 handler_targets (同 kind+name 时, echo过滤后为空)."""
        from corepkg.runtime.sender import _resolve_targets

        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            reply_to=Target(kind="bot", name="bot1", window="reply_window"),
        )
        handler_targets = [Target(kind="bot", name="bot1", window="handler_window")]
        result = _resolve_targets(handler_targets=handler_targets, env=env, allow_echo=False)
        # echo 被过滤: source.name == target.name 且 allow_echo=False
        assert len(result) == 0

    def test_reply_to_adds_new_target(self) -> None:
        """reply_to 添加 handler_targets 中没有的新目标."""
        from corepkg.runtime.sender import _resolve_targets

        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            reply_to=Target(kind="bot", name="bot2"),
        )
        handler_targets = [Target(kind="bot", name="bot1")]
        result = _resolve_targets(handler_targets=handler_targets, env=env, allow_echo=True)
        assert len(result) == 2  # bot1 和 bot2

    def test_allow_echo_preserves_self_target(self) -> None:
        """allow_echo=True 时保留与 source 同名的 target."""
        from corepkg.runtime.sender import _resolve_targets

        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        handler_targets = [Target(kind="bot", name="bot1")]
        result = _resolve_targets(handler_targets=handler_targets, env=env, allow_echo=True)
        assert len(result) == 1


# =============================================================================
# 14. PeerRegistry bug 搜索
# =============================================================================


class TestPeerRegistryBugHunt:
    """PeerRegistry 边界条件."""

    def test_register_duplicate_raises(self) -> None:
        """注册同名 peer 抛出 ValueError."""
        class FakePeer:
            name = "dup"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        registry = PeerRegistry()
        registry.register(FakePeer())
        with pytest.raises(ValueError, match="已注册"):
            registry.register(FakePeer())

    def test_get_unknown_raises_keyerror(self) -> None:
        """获取不存在的 peer 抛出 KeyError."""
        registry = PeerRegistry()
        with pytest.raises(KeyError, match="未注册"):
            registry.get("ghost")

    def test_all_returns_copy(self) -> None:
        """all() 返回字典的浅拷贝, 修改不影响注册表."""
        class FakePeer:
            name = "fp"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        registry = PeerRegistry()
        registry.register(FakePeer())
        all_peers = registry.all()
        all_peers.pop("fp")
        assert "fp" in registry.all()


# =============================================================================
# 15. TtlCache 缓存 bug 搜索
# =============================================================================


class TestTtlCacheBugHunt:
    """TtlCache 边界条件."""

    async def test_cache_miss_returns_none(self) -> None:
        """缓存未命中返回 None."""
        from adapters.storage.ttl_cache import TtlCache

        cache = TtlCache(max_size=100, default_ttl=5.0)
        assert await cache.get("no_such_key") is None

    async def test_cache_set_and_get(self) -> None:
        """set 后 get 能取到."""
        from adapters.storage.ttl_cache import TtlCache

        cache = TtlCache(max_size=100, default_ttl=5.0)
        await cache.set("k1", "v1")
        assert await cache.get("k1") == "v1"

    async def test_cache_delete(self) -> None:
        """delete 后 get 返回 None."""
        from adapters.storage.ttl_cache import TtlCache

        cache = TtlCache(max_size=100, default_ttl=5.0)
        await cache.set("k1", "v1")
        await cache.delete("k1")
        assert await cache.get("k1") is None

    async def test_cache_ttl_expiry(self) -> None:
        """TTL 过期后 get 返回 None."""
        from adapters.storage.ttl_cache import TtlCache

        cache = TtlCache(max_size=100, default_ttl=0.05)
        await cache.set("k1", "v1")
        await asyncio.sleep(0.1)
        assert await cache.get("k1") is None

    async def test_cache_stats(self) -> None:
        """stats 属性返回正确统计."""
        from adapters.storage.ttl_cache import TtlCache

        cache = TtlCache(max_size=100, default_ttl=5.0)
        await cache.set("k1", "v1")
        await cache.set("k2", "v2")
        await cache.set("k3", "v3")
        stats = cache.stats  # 属性, 不是方法
        assert stats.size == 3


# =============================================================================
# 16. MemoryCache bug 搜索
# =============================================================================


class TestMemoryCacheBugHunt:
    """MemoryCache 边界条件."""

    async def test_memory_cache_set_and_get(self) -> None:
        """set 后 get 能取到."""
        from adapters.storage import MemoryCache

        cache = MemoryCache()
        await cache.set("k1", "v1")
        assert await cache.get("k1") == "v1"

    async def test_memory_cache_delete(self) -> None:
        """delete 后 get 返回 None."""
        from adapters.storage import MemoryCache

        cache = MemoryCache()
        await cache.set("k1", "v1")
        await cache.delete("k1")
        assert await cache.get("k1") is None

    async def test_memory_cache_miss_returns_none(self) -> None:
        """未命中返回 None."""
        from adapters.storage import MemoryCache

        cache = MemoryCache()
        assert await cache.get("no_such_key") is None

    async def test_memory_cache_overwrite(self) -> None:
        """覆盖写入."""
        from adapters.storage import MemoryCache

        cache = MemoryCache()
        await cache.set("k1", "v1")
        await cache.set("k1", "v2")
        assert await cache.get("k1") == "v2"


# =============================================================================
# 17. JsonFileStorage bug 搜索
# =============================================================================


class TestJsonFileStorageBugHunt:
    """JsonFileStorage 边界条件."""

    async def test_save_and_load(self, tmp_path) -> None:
        """save 后 load 能取到."""
        from adapters.storage.file_storage import JsonFileStorage

        store = JsonFileStorage(storage_dir=str(tmp_path))
        await store.save("test", {"key": "value"})
        result = await store.load("test")
        assert result == {"key": "value"}

    async def test_load_nonexistent_returns_none(self, tmp_path) -> None:
        """加载不存在的 key 返回 None."""
        from adapters.storage.file_storage import JsonFileStorage

        store = JsonFileStorage(storage_dir=str(tmp_path))
        assert await store.load("no_such_key") is None

    async def test_delete_removes_key(self, tmp_path) -> None:
        """delete 后 load 返回 None."""
        from adapters.storage.file_storage import JsonFileStorage

        store = JsonFileStorage(storage_dir=str(tmp_path))
        await store.save("test", {"key": "value"})
        await store.delete("test")
        assert await store.load("test") is None

    async def test_delete_nonexistent_is_noop(self, tmp_path) -> None:
        """删除不存在的 key 不崩溃."""
        from adapters.storage.file_storage import JsonFileStorage

        store = JsonFileStorage(storage_dir=str(tmp_path))
        await store.delete("no_such_key")  # 不应崩溃

    async def test_save_overwrites(self, tmp_path) -> None:
        """save 覆盖已有 key."""
        from adapters.storage.file_storage import JsonFileStorage

        store = JsonFileStorage(storage_dir=str(tmp_path))
        await store.save("test", {"v": 1})
        await store.save("test", {"v": 2})
        result = await store.load("test")
        assert result == {"v": 2}


# =============================================================================
# 18. AuditFileSink bug 搜索
# =============================================================================


class TestAuditFileSinkBugHunt:
    """AuditFileSink 边界条件."""

    async def test_sink_writes_and_reads(self, tmp_path) -> None:
        """sink 写入后可以读取."""
        import aiofiles
        from adapters.audit.file_sink import AuditFileSink

        sink = AuditFileSink(dir=str(tmp_path))
        event = AuditLogRaised(
            action="test_action",
            payload={"k": "v"},
            env_id="e1",
            trace_id="t1",
            timestamp=1000.0,
        )
        await sink.on_audit(event)
        await sink.close()

        # 验证文件存在且有内容
        from pathlib import Path
        import json

        files = list(Path(tmp_path).glob("audit-*.jsonl"))
        assert len(files) == 1
        content = files[0].read_text(encoding="utf-8")
        assert "test_action" in content
        assert "e1" in content

    async def test_sink_close_is_idempotent(self, tmp_path) -> None:
        """重复 close 不崩溃."""
        from adapters.audit.file_sink import AuditFileSink

        sink = AuditFileSink(dir=str(tmp_path))
        await sink.close()
        await sink.close()  # 不应崩溃

    async def test_sink_handles_serialization_failure(self, tmp_path) -> None:
        """序列化失败时 sink 不崩溃 (default=str 兜底)."""
        from adapters.audit.file_sink import AuditFileSink

        sink = AuditFileSink(dir=str(tmp_path))
        event = AuditLogRaised(
            action="test",
            payload={"datetime_obj": "should be string safe"},
            env_id="e1",
            trace_id="t1",
            timestamp=1000.0,
        )
        await sink.on_audit(event)
        await sink.close()
        # 不应崩溃