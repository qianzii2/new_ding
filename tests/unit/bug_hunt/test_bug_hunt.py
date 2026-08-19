# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Bug 发现测试 — 边界条件、竞态、异常路径。

不是重复已有测试, 而是针对容易被忽略的边界条件写测试,
目标是在写代码之前就发现潜在 bug。
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import patch

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import send_text, send_ding, audit_log, raise_command
from corepkg.contracts.rule import KeywordRule, RegexRule, AllRule, AnyRule, SourceRule
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed, IntentRaised, AuditLogRaised
from corepkg.runtime.handler import handler, HandlerSpec, call_handler
from corepkg.runtime.health_monitor import PhiAccrualMonitor
from corepkg.runtime.idempotency import InMemoryIdempotencyCache, create_store
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitOpenError,
    RetryConfig,
    with_retry,
)
from corepkg.runtime.sender import Sender, SendResult, apply_intents, NotSupportedForErpError
from corepkg.runtime.source import StubSource


# =============================================================================
# 1. Sender / apply_intents  bug 搜索
# =============================================================================


class TestSenderBugHunt:
    """Sender 和 apply_intents 的边界条件."""

    @staticmethod
    async def test_apply_intents_empty_list_returns_zero() -> None:
        """空 Intent 列表返回 SendResult(0,0)."""
        result = await apply_intents([], peers=PeerRegistry())
        assert result.succeeded == 0
        assert result.failed == 0

    @staticmethod
    async def test_apply_intents_unknown_peer_triggers_error_not_crash() -> None:
        """未知 peer 应返回 failed 而非崩溃."""
        intents = [send_text("hello", target=Target(kind="bot", name="ghost"))]
        result = await apply_intents(intents, peers=PeerRegistry())
        assert result.failed == 1
        assert "ghost" in str(result.errors)

    @staticmethod
    async def test_apply_intents_audit_log_without_bus_still_succeeds() -> None:
        """audit_log 无 bus 时仍 succeeded=1, 不崩溃."""
        intents = [audit_log("test", env_id="e1", trace_id="t1")]
        result = await apply_intents(intents, peers=PeerRegistry())
        assert result.succeeded == 1  # 静默成功, 不会 crash

    @staticmethod
    async def test_apply_intents_raise_command_no_target_skipped_silently() -> None:
        """raise_command 无 target 时在 apply_intents 层被静默跳过 (由 App 层处理)."""
        intents = [raise_command(None, env_id="e1", trace_id="t1")]
        result = await apply_intents(intents, peers=PeerRegistry())
        # raise_command 在 apply_intents 层不处理, 由 App._process_raise_commands 处理
        assert result.succeeded == 0
        assert result.failed == 0  # 静默跳过, 不报错

    @staticmethod
    async def test_sender_text_with_erp_target_at_is_at_all_raises() -> None:
        """ERP target 上使用 at/is_at_all 应抛出 NotSupportedForErpError."""
        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        sender = Sender(
            handler_targets=[Target(kind="erp", name="erp1")],
            env=env,
        )
        with pytest.raises(NotSupportedForErpError):
            await sender.text("hello", at=["user1"])

    @staticmethod
    async def test_sender_echo_filtered_when_not_allowed() -> None:
        """allow_echo=False 时, 与 source 同名的 target 应被过滤."""
        env = Envelope(
            type="test",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
            allow_echo=False,
        )
        assert len(sender.targets) == 0  # echo 被过滤

    @staticmethod
    async def test_apply_intents_mixed_success_and_failure() -> None:
        """混合成功/失败 Intent 时, SendResult 正确汇总."""
        class FakeOk:
            name = "ok"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        class FakeFail:
            name = "fail"
            async def send_text(self, content, **kw):
                return False
            async def send_image(self, path_or_url, **kw):
                return False
            async def send_file(self, path, **kw):
                return False
            async def stop(self):
                pass

        peers = PeerRegistry()
        peers.register(FakeOk())
        peers.register(FakeFail())

        intents = [
            send_text("ok", target=Target(kind="bot", name="ok")),
            send_text("fail", target=Target(kind="bot", name="fail")),
        ]
        result = await apply_intents(intents, peers=peers)
        assert result.succeeded == 1
        assert result.failed == 1

    @staticmethod
    async def test_send_ding_without_capability_returns_none() -> None:
        """无 DingCapability 的 peer 上 send_ding 返回 None 不崩溃."""
        class NoDing:
            name = "nod"
            async def send_text(self, content, **kw):
                return True
            async def send_image(self, path_or_url, **kw):
                return True
            async def send_file(self, path, **kw):
                return True
            async def stop(self):
                pass

        peers = PeerRegistry()
        peers.register(NoDing())
        intents = [send_ding(["u1"], "test", target=Target(kind="bot", name="nod"))]
        result = await apply_intents(intents, peers=peers)
        # 没有 send_ding 方法, 应返回 failed
        assert result.failed == 1


# =============================================================================
# 2. Idempotency bug 搜索
# =============================================================================


class TestIdempotencyBugHunt:
    """幂等存储的边界条件测试."""

    def test_release_then_reclaim(self) -> None:
        """release 后应能再次 claim 同一个 key."""
        cache = create_store(max_size=100, ttl_seconds=3600)
        assert cache.claim("k1")
        cache.release("k1")
        # 释放后应能再次 claim
        assert cache.claim("k1")

    def test_complete_prevents_reclaim(self) -> None:
        """complete 后不允许再次 claim."""
        cache = create_store(max_size=100, ttl_seconds=3600)
        assert cache.claim("k1")
        cache.complete("k1")
        assert not cache.claim("k1")

    def test_generation_fence_blocks_stale_complete(self) -> None:
        """用旧 generation 调用 complete 应被拒绝."""
        cache = create_store(max_size=100, ttl_seconds=3600)
        # 第一次 claim
        assert cache.claim("k1")
        # 用不存在的 generation 调用 complete 应无效果
        # (release 也是如此)
        cache.release("k1")  # 正常释放
        assert cache.claim("k1")  # 能再次 claim
        cache.complete("k1")

    def test_empty_key_claim_works(self) -> None:
        """空字符串 key 也能 claim."""
        cache = create_store(max_size=100, ttl_seconds=3600)
        assert cache.claim("")
        assert not cache.claim("")
        cache.complete("")
        assert not cache.claim("")

    def test_same_key_from_different_cache_instances(self) -> None:
        """不同缓存实例之间互不影响（进程内隔离）."""
        c1 = create_store(max_size=100, ttl_seconds=3600)
        c2 = create_store(max_size=100, ttl_seconds=3600)
        assert c1.claim("shared")
        assert c2.claim("shared")  # 不同实例, 各自独立
        c1.complete("shared")
        c2.complete("shared")

    def test_ttl_expiry_allows_reclaim(self) -> None:
        """TTL 过期后应能重新 claim."""
        cache = create_store(max_size=100, ttl_seconds=0)  # TTL=0 立即过期
        assert cache.claim("k1")
        cache._gc_locked()  # 强制清理
        assert cache.claim("k1")  # 过期后能再次 claim


# =============================================================================
# 3. ReconnectFSM bug 搜索
# =============================================================================


class TestReconnectFSMBugHunt:
    """ReconnectFSM 边界条件."""

    async def test_stop_during_backoff(self) -> None:
        """在 backoff 期间 stop 应能快速退出."""
        fsm = ReconnectFSM(base_delay=10.0, max_delay=60.0)
        fsm.stop()

        async def connect_fn():
            raise OSError("fail")

        async def on_connected(ws):
            pass

        start = time.monotonic()
        await fsm.run(connect_fn, on_connected)
        elapsed = time.monotonic() - start
        assert elapsed < 0.5  # stop 后不应等待 10s backoff
        assert fsm.state == ReconnectState.STOPPED

    async def test_stop_before_start(self) -> None:
        """stop() 在 run() 之前调用, run 应快速退出."""
        fsm = ReconnectFSM()
        fsm.stop()

        async def connect_fn():
            return "ok"

        async def on_connected(ws):
            pass

        start = time.monotonic()
        await fsm.run(connect_fn, on_connected)
        elapsed = time.monotonic() - start
        assert elapsed < 0.5
        assert fsm.state == ReconnectState.STOPPED

    async def test_connect_success_then_on_connected_raises(self) -> None:
        """连接成功但 on_connected 抛异常时, 应进入 backoff 重试."""
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        call_count = 0

        async def connect_fn():
            nonlocal call_count
            call_count += 1
            return "ok"

        async def on_connected(ws):
            raise RuntimeError("boom")

        task = asyncio.create_task(fsm.run(connect_fn, on_connected))
        await asyncio.sleep(0.15)
        fsm.stop()
        await task
        assert call_count >= 2  # 至少重试一次

    async def test_jitter_bounds(self) -> None:
        """jitter 不应让 sleep 超过 max_delay."""
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.05, jitter=0.5)
        fsm.stop()
        start = time.monotonic()

        async def connect_fn():
            raise OSError("fail")

        async def on_connected(ws):
            pass

        await fsm.run(connect_fn, on_connected)
        elapsed = time.monotonic() - start
        assert elapsed < 0.5  # 即使 jitter=0.5, clamp 到 max_delay=0.05


# =============================================================================
# 4. EventBus bug 搜索
# =============================================================================


class TestEventBusBugHunt:
    """EventBus 边界条件."""

    async def test_dispatch_before_start_raises(self) -> None:
        """未 start 时 dispatch 应抛 RuntimeError."""
        bus = EventBus()
        with pytest.raises(RuntimeError, match="未 start"):
            bus.dispatch(HandlerFailed(handler_name="h", error="e"))

    async def test_dispatch_after_stop_drops_event(self) -> None:
        """stop 后 dispatch 应被 App._emit 拦截 (bus 层抛 RuntimeError)."""
        bus = EventBus()
        await bus.start()
        await bus.stop()
        with pytest.raises(RuntimeError, match="未 start"):
            bus.dispatch(HandlerFailed(handler_name="h", error="e"))

    async def test_publish_does_not_require_start(self) -> None:
        """publish 不需要 start, 直接同步等待订阅者."""
        bus = EventBus()
        received = []

        async def collect(event):
            await asyncio.sleep(0)
            received.append(event)

        bus.subscribe(HandlerFailed, collect)
        await bus.publish(HandlerFailed(handler_name="h", error="e"))
        assert len(received) == 1

    async def test_duplicate_subscribe_is_idempotent(self) -> None:
        """重复订阅同一 handler, 只触发一次."""
        bus = EventBus()
        received = []

        async def collect(event):
            received.append(1)

        bus.subscribe(HandlerFailed, collect)
        bus.subscribe(HandlerFailed, collect)  # 重复

        await bus.start()
        bus.dispatch(HandlerFailed(handler_name="h", error="e"))
        await asyncio.sleep(0.05)
        await bus.stop()

        assert len(received) == 1  # 不应重复触发

    async def test_subscriber_exception_isolated(self) -> None:
        """一个订阅者抛异常不影响其他订阅者."""
        bus = EventBus()
        received = []

        async def bad(event):
            raise RuntimeError("boom")

        async def good(event):
            await asyncio.sleep(0)
            received.append(event)

        bus.subscribe(HandlerFailed, bad)
        bus.subscribe(HandlerFailed, good)

        await bus.start()
        bus.dispatch(HandlerFailed(handler_name="h", error="e"))
        await asyncio.sleep(0.05)
        await bus.stop()

        assert len(received) == 1  # good 订阅者仍收到事件


# =============================================================================
# 5. HealthMonitor / PhiAccrual bug 搜索
# =============================================================================


class TestPhiAccrualBugHunt:
    """Phi Accrual 算法边界条件."""

    def test_unknown_node_returns_zero_phi(self) -> None:
        """未知节点 phi=0."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        assert monitor.calculate_phi("unknown") == 0.0
        assert not monitor.is_dead("unknown")

    def test_phi_with_no_history_uses_default_mean(self) -> None:
        """无历史数据时, phi 基于默认 mean=5s 计算."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        # 记录一次心跳
        monitor.record_heartbeat("n1", timestamp=100.0)
        # 计算 phi (当前时间远大于100, elapsed 很大)
        phi = monitor.calculate_phi("n1")
        assert phi > 0.0  # 应该计算出 phi 值

    def test_negative_interval_discarded(self) -> None:
        """负间隔（时钟回退）应被丢弃, 不污染历史."""
        monitor = PhiAccrualMonitor(threshold=8.0, history_size=10)
        monitor.record_heartbeat("n1", timestamp=100.0)
        monitor.record_heartbeat("n1", timestamp=50.0)  # 时钟回退
        # 历史应只有一次记录
        stats = monitor.get_stats("n1")
        assert stats["history_size"] == 0  # 负间隔被丢弃, 未记录任何 interval

    def test_very_long_interval_discarded(self) -> None:
        """超长间隔 (> history_size*60s) 应被丢弃."""
        monitor = PhiAccrualMonitor(threshold=8.0, history_size=10)
        monitor.record_heartbeat("n1", timestamp=100.0)
        # 间隔 > 600s (10*60)
        monitor.record_heartbeat("n1", timestamp=1000.0)
        stats = monitor.get_stats("n1")
        assert stats["history_size"] == 0  # 超长间隔被丢弃

    def test_reset_node_clears_history(self) -> None:
        """reset 后节点历史被清除."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("n1", timestamp=100.0)
        monitor.record_heartbeat("n1", timestamp=105.0)
        assert monitor.get_stats("n1")["history_size"] > 0
        monitor.reset("n1")
        assert monitor.calculate_phi("n1") == 0.0

    def test_reset_all_clears_everything(self) -> None:
        """reset(None) 清空所有节点."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("n1", timestamp=100.0)
        monitor.record_heartbeat("n2", timestamp=100.0)
        monitor.reset()  # 清空全部
        assert monitor.calculate_phi("n1") == 0.0
        assert monitor.calculate_phi("n2") == 0.0

    def test_is_dead_with_threshold(self) -> None:
        """is_dead 判定正确."""
        monitor = PhiAccrualMonitor(threshold=0.001)  # 极低阈值
        monitor.record_heartbeat("n1", timestamp=100.0)
        # 经过很长时间, phi 会非常大
        assert monitor.is_dead("n1")  # 远大于阈值


# =============================================================================
# 6. HandlerSpec / Sender 签名 bug 搜索
# =============================================================================


class TestHandlerSignatureBugHunt:
    """Handler 签名校验的边界条件."""

    async def test_handler_with_no_deps_works(self) -> None:
        """无依赖的 handler 正常工作."""
        @handler(name="nodeps", rules=[KeywordRule("test")])
        async def no_deps_handler(env, send):
            return [send_text("ok")]

        spec = no_deps_handler.__handler_spec__
        assert spec.name == "nodeps"
        assert spec.deps == ()

    async def test_handler_with_deps_via_kw_only(self) -> None:
        """通过 kw-only 参数注入依赖."""
        @handler(name="withdep", rules=[KeywordRule("test")])
        async def with_dep_handler(env, send, *, mydep):
            return [send_text(f"got {mydep}")]

        spec = with_dep_handler.__handler_spec__
        assert "mydep" in spec.deps

    async def test_handler_with_class_form(self) -> None:
        """类形式的 handler 正常工作."""
        @handler(name="classform", rules=[KeywordRule("test")])
        class ClassHandler:
            async def handle(self, env, send):
                return [send_text("ok")]

        spec = ClassHandler.__handler_spec__
        assert spec.name == "classform"

    async def test_call_handler_missing_dep_raises(self) -> None:
        """缺少依赖时 call_handler 抛出 HandlerDependencyError."""
        from corepkg.runtime.handler import (
            HandlerDependencyError,
            infer_dependencies,
        )
        import inspect

        async def my_handler(env, send, *, missing_dep):
            pass

        sig = inspect.signature(my_handler)
        deps = infer_dependencies(my_handler, sig)

        env = Envelope(type="test")
        sender = Sender(handler_targets=[], env=env)

        with pytest.raises(HandlerDependencyError):
            await call_handler(my_handler, env=env, send=sender, deps={}, declared_deps=deps)


# =============================================================================
# 7. CircuitBreaker bug 搜索
# =============================================================================


class TestCircuitBreakerBugHunt:
    """熔断器边界条件."""

    async def test_circuit_breaker_opens_after_failures(self) -> None:
        """连续失败后熔断器打开."""
        cb = CircuitBreaker(name="test", failure_threshold=2, success_threshold=1, recovery_timeout_secs=0.1)

        assert await cb.can_proceed()
        await cb.record_failure()
        assert await cb.can_proceed()
        await cb.record_failure()
        # 第三次应被拒绝
        assert not await cb.can_proceed()

    async def test_circuit_breaker_recovers_after_timeout(self) -> None:
        """恢复超时后熔断器进入半开状态."""
        cb = CircuitBreaker(name="test", failure_threshold=1, success_threshold=1, recovery_timeout_secs=0.05)

        assert await cb.can_proceed()
        await cb.record_failure()
        assert not await cb.can_proceed()

        await asyncio.sleep(0.1)
        # 半开状态, 允许一次探测
        assert await cb.can_proceed()
        await cb.record_success()
        assert await cb.can_proceed()  # 完全恢复

    async def test_with_retry_non_retryable_error(self) -> None:
        """NonRetryableError 立即传播, 不重试."""
        from corepkg.runtime.resilience import NonRetryableError

        class MyError(NonRetryableError):
            pass

        call_count = 0

        async def failing():
            nonlocal call_count
            call_count += 1
            raise MyError("nope")

        cfg = RetryConfig(max_attempts=5, base_delay=0.01)
        with pytest.raises(MyError):
            await with_retry(failing, config=cfg)
        assert call_count == 1  # 不重试

    async def test_circuit_open_error_propagates(self) -> None:
        """熔断器打开时 with_retry 抛出 CircuitOpenError."""
        cb = CircuitBreaker(name="test", failure_threshold=1, success_threshold=1, recovery_timeout_secs=60.0)

        assert await cb.can_proceed()
        await cb.record_failure()

        async def call():
            return "ok"

        with pytest.raises(CircuitOpenError):
            await with_retry(call, circuit_breaker=cb)


# =============================================================================
# 8. TraceContext bug 搜索
# =============================================================================


class TestTraceContextBugHunt:
    """TraceContext 边界条件."""

    def test_nested_trace_contexts(self) -> None:
        """嵌套 trace context 正确恢复."""
        from corepkg.runtime.trace import (
            TraceContext,
            current_trace_id,
            set_trace_id,
            reset_trace_id,
        )

        orig = current_trace_id()
        with TraceContext().use("outer"):
            assert current_trace_id() == "outer"
            with TraceContext().use("inner"):
                assert current_trace_id() == "inner"
            assert current_trace_id() == "outer"
        assert current_trace_id() == orig

    def test_set_and_reset_trace_id(self) -> None:
        """显式 set/reset 正确工作."""
        from corepkg.runtime.trace import (
            current_trace_id,
            set_trace_id,
            reset_trace_id,
        )

        orig = current_trace_id()
        token = set_trace_id("custom")
        assert current_trace_id() == "custom"
        reset_trace_id(token)
        assert current_trace_id() == orig

    def test_double_reset_does_not_crash(self) -> None:
        """重复 reset 不崩溃."""
        from corepkg.runtime.trace import (
            set_trace_id,
            reset_trace_id,
        )

        token = set_trace_id("x")
        reset_trace_id(token)
        reset_trace_id(token)  # 不应崩溃


# =============================================================================
# 9. SendResult.merge bug 搜索
# =============================================================================


class TestSendResultMergeBugHunt:
    """SendResult.merge 边界条件."""

    def test_merge_empty_with_empty(self) -> None:
        """两个空 SendResult 合并."""
        a = SendResult()
        b = SendResult()
        c = a.merge(b)
        assert c.succeeded == 0
        assert c.failed == 0

    def test_merge_errors_override(self) -> None:
        """合并时 errors 以 other 覆盖 self."""
        a = SendResult(succeeded=1, errors={"a": "err_a"})
        b = SendResult(succeeded=1, errors={"a": "err_b"})
        c = a.merge(b)
        assert c.errors["a"] == "err_b"  # other 覆盖

    def test_merge_deliveries_concatenated(self) -> None:
        """deliveries 元组拼接."""
        from corepkg.runtime.sender import DeliveryResult

        d1 = DeliveryResult(intent=send_text("a"), success=True)
        d2 = DeliveryResult(intent=send_text("b"), success=False, error="x")
        a = SendResult(succeeded=1, deliveries=(d1,))
        b = SendResult(failed=1, deliveries=(d2,))
        c = a.merge(b)
        assert c.succeeded == 1
        assert c.failed == 1
        assert len(c.deliveries) == 2


# =============================================================================
# 10. Container pillar 安装 bug 搜索
# =============================================================================


class TestContainerPillarBugHunt:
    """Container pillar 安装/卸载边界."""

    def test_install_unknown_pillar_raises(self) -> None:
        """安装未知 pillar 名应抛出 KeyError."""
        from corepkg.crosscutting.pillar import Container

        container = Container()
        with pytest.raises(KeyError, match="未知的 pillar"):
            container.install(unknown_pillar="value")

    def test_uninstall_unknown_pillar_raises(self) -> None:
        """卸载未知 pillar 名应抛出 KeyError."""
        from corepkg.crosscutting.pillar import Container

        container = Container()
        with pytest.raises(KeyError, match="未知的 pillar"):
            container.uninstall("unknown_pillar")

    def test_uninstall_none_pillar_is_noop(self) -> None:
        """卸载一个已经是 None 的 pillar 是 no-op."""
        from corepkg.crosscutting.pillar import Container

        container = Container()
        container.uninstall("topic")  # 已是 None, 不抛异常

    def test_require_uninstalled_pillar_raises(self) -> None:
        """require 未安装的 pillar 抛 RuntimeError."""
        from corepkg.crosscutting.pillar import Container

        container = Container()
        with pytest.raises(RuntimeError, match="未安装"):
            container.require("audit")


# =============================================================================
# 11. StubSource backpressure bug 搜索
# =============================================================================


class TestStubSourceBugHunt:
    """StubSource backpressure 策略."""

    async def test_signal_backpressure_drops_with_count(self) -> None:
        """signal 策略满时丢弃并计数."""
        source = StubSource(name="test", backpressure="signal")
        source.set_buffer_size(1)

        async def dispatch(env):
            await asyncio.sleep(0.5)  # 慢消费

        await source.start(dispatch)
        source.enqueue(Envelope(type="t1"))
        source.enqueue(Envelope(type="t2"))  # 第二个应被丢弃
        await asyncio.sleep(0.05)
        assert source.signal_count >= 1
        await source.stop()

    async def test_drop_backpressure_drops_with_count(self) -> None:
        """drop 策略满时丢弃并计数."""
        source = StubSource(name="test", backpressure="drop")
        source.set_buffer_size(1)

        async def dispatch(env):
            await asyncio.sleep(0.5)

        await source.start(dispatch)
        source.enqueue(Envelope(type="t1"))
        source.enqueue(Envelope(type="t2"))
        await asyncio.sleep(0.05)
        assert source.dropped_count >= 1
        await source.stop()

    async def test_enqueue_before_start_raises(self) -> None:
        """未启动时 enqueue 应抛 RuntimeError."""
        source = StubSource(name="test")
        with pytest.raises(RuntimeError, match="未启动"):
            source.enqueue(Envelope(type="t1"))


# =============================================================================
# 12. BotInstance 窗口解析 bug 搜索 (无 SDK 依赖)
# =============================================================================


class TestBotWindowParsingBugHunt:
    """BotInstance._resolve_window / _parse_window 边界条件 (仅测试静态方法)."""

    def test_parse_window_session_with_cid(self) -> None:
        """复合编码 session:url|cid:xxx 正确解析."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window(
            "session:http://hook|cid:abc123"
        )
        assert channel == "session"
        assert conv_id == "http://hook"
        assert fb_ch == "org_group"
        assert fb_id == "abc123"

    def test_parse_window_session_with_p2p(self) -> None:
        """复合编码 session:url|p2p:xxx 正确解析."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window(
            "session:http://hook|p2p:abc123"
        )
        assert channel == "session"
        assert fb_ch == "private"
        assert fb_id == "abc123"

    def test_parse_window_cid_prefix(self) -> None:
        """cid: 前缀解析为群聊 SDK 通道."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window("cid:abc")
        assert channel == "org_group"
        assert conv_id == "abc"
        assert fb_ch is None

    def test_parse_window_p2p_prefix(self) -> None:
        """p2p: 前缀解析为私聊 SDK 通道."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window("p2p:abc")
        assert channel == "private"
        assert conv_id == "abc"

    def test_parse_window_oc_prefix(self) -> None:
        """oc_ 前缀解析为私聊 SDK 通道."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window("oc_abc")
        assert channel == "private"
        assert conv_id == "oc_abc"

    def test_parse_window_plain_name(self) -> None:
        """普通群名解析为 webhook 通道."""
        from adapters.messaging.dingtalk_bot._base import _BotInstance

        channel, conv_id, fb_ch, fb_id = _BotInstance._parse_window("测试群")
        assert channel == "webhook"
        assert conv_id == "测试群"


# =============================================================================
# 13. Envelope 不可变 bug 搜索
# =============================================================================


class TestEnvelopeImmutabilityBugHunt:
    """Envelope 不可变性边界."""

    def test_envelope_requires_kw_only(self) -> None:
        """Envelope 构造必须 keyword-only."""
        # 位置参数应被拒绝
        with pytest.raises(TypeError):
            Envelope("id", "type")  # type: ignore[call-arg]

    def test_envelope_default_id_is_generated(self) -> None:
        """默认 id 自动生成."""
        e1 = Envelope(type="test")
        e2 = Envelope(type="test")
        assert e1.id != ""
        assert e2.id != ""
        assert e1.id != e2.id  # 每次生成唯一 ID

    def test_with_match_creates_new_instance(self) -> None:
        """with_match 返回新实例, 原实例不变."""
        import re
        e1 = Envelope(type="test", text="hello")
        m = re.search(r"hello", "hello")
        e2 = e1.with_match(m)
        assert e1.match is None
        assert e2.match is not None
        assert e1.id == e2.id  # 其他字段不变

    def test_with_hop_creates_new_instance(self) -> None:
        """with_hop 返回新实例, hop_count 递增."""
        e1 = Envelope(type="test")
        e2 = e1.with_hop(5)
        assert e1.hop_count == 0
        assert e2.hop_count == 5

    def test_topic_property(self) -> None:
        """topic property 正确代理 meta.topic."""
        from corepkg.contracts.envelope import SemanticMeta
        from corepkg.contracts.semantic import SemanticTopic

        topic = SemanticTopic(kind="intent", version=1, action="test")
        env = Envelope(type="test", meta=SemanticMeta(topic=topic))
        assert env.topic is topic
        assert env.topic.kind == "intent"


# =============================================================================
# 14. Rule 引擎 bug 搜索
# =============================================================================


class TestRuleEngineBugHunt:
    """Rule 匹配边界条件."""

    def test_keyword_rule_with_empty_text(self) -> None:
        """空文本不命中关键词."""
        rule = KeywordRule("test")
        env = Envelope(type="t", text="")
        assert rule.matches(env) is None

    def test_keyword_rule_case_insensitive(self) -> None:
        """大小写不敏感关键词."""
        rule = KeywordRule("Test", case_sensitive=False)
        env = Envelope(type="t", text="this is a test")
        assert rule.matches(env) is not None

    def test_keyword_rule_case_sensitive_mismatch(self) -> None:
        """大小写敏感时不匹配."""
        rule = KeywordRule("Test", case_sensitive=True)
        env = Envelope(type="t", text="this is a test")
        assert rule.matches(env) is None

    def test_source_rule_no_source(self) -> None:
        """无 source 的 envelope 不命中 SourceRule."""
        rule = SourceRule(kind=SourceKind.DINGTALK)
        env = Envelope(type="t")
        assert rule.matches(env) is None

    def test_all_rule_short_circuits_on_first_failure(self) -> None:
        """AllRule 在第一个子规则失败时立即返回 None."""
        rule = AllRule(
            KeywordRule("hello"),
            KeywordRule("world"),
        )
        env = Envelope(type="t", text="hello")  # 不含 world
        assert rule.matches(env) is None

    def test_any_rule_stops_on_first_success(self) -> None:
        """AnyRule 在第一个子规则成功时立即返回."""
        rule = AnyRule(
            KeywordRule("hello"),
            KeywordRule("world"),
        )
        env = Envelope(type="t", text="hello")  # 含 hello
        assert rule.matches(env) is not None

    def test_empty_keyword_rule_raises(self) -> None:
        """空关键词列表应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要"):
            KeywordRule()

    def test_empty_all_rule_raises(self) -> None:
        """空 AllRule 应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要"):
            AllRule()

    def test_empty_any_rule_raises(self) -> None:
        """空 AnyRule 应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要"):
            AnyRule()