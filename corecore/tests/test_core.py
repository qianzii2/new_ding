"""
Corecore Python 测试

设计目标：
- 校验 Python ↔ Rust 互操作的所有核心路径
- 任何 `ImportError` 都视为构建问题，**必须失败**（不是 skip）

运行：`pytest corecore/tests/test_core.py -v`
"""

from __future__ import annotations

import asyncio
import time

import pytest


def _require_corecore() -> None:
    """在测试开始前强制导入，避免 skip 隐藏构建错误。"""
    from corecore import (  # type: ignore  # noqa: F401
        RuleEngine,
        IdempotencyStore,
        SlidingWindowRateLimiter,
        CircuitBreaker,
        Envelope,
        MatchResult,
    )


_require_corecore()
from corecore import (  # noqa: E402  必须放在 _require_corecore 之后
    RuleEngine,
    IdempotencyStore,
    SlidingWindowRateLimiter,
    CircuitBreaker,
    Envelope,
    MatchResult,
    ClaimResult,
    RateLimitResult,
    CircuitState,
    CircuitBreakerRegistry,
    CircuitOpenError,
    create_rule_engine,
    create_idempotency_store,
    create_rate_limiter,
    create_circuit_breaker,
    create_circuit_breaker_registry,
)


class TestRuleEngine:
    def test_engine_creation(self):
        engine = RuleEngine(cache_capacity=1000)
        assert engine.rule_count() == 0

    def test_add_keyword_rule_and_match(self):
        engine = RuleEngine()
        engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
        assert engine.rule_count() == 1
        results = engine.match_text("我要取消订单")
        assert len(results) == 1
        assert isinstance(results[0], MatchResult)
        assert results[0].matched is True

    def test_add_regex_rule(self):
        engine = RuleEngine()
        engine.add_regex_rule(r"order-\d{6,}")
        assert engine.rule_count() == 1
        assert engine.match_text("order-123456")[0].matched
        assert engine.match_text("order-123") == []

    def test_add_type_rule(self):
        engine = RuleEngine()
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        # 命中两条
        assert engine.type_matches_any("dingtalk.message")
        assert engine.type_matches_any("erp.order.cancel")
        # 仅 dingtalk.* 匹配单段
        assert not engine.type_matches_any("dingtalk")
        assert not engine.type_matches_any("dingtalk.message.card")
        # 未注册的 type
        assert not engine.type_matches_any("unknown.x")

    def test_batch_match_with_msg_kind(self):
        engine = RuleEngine()
        engine.add_keyword_rule(["订单"], case_sensitive=False)
        engine.add_msg_kind_rule(["text"])  # 仅 text 计入命中
        results = engine.match_batch(
            ["我要取消订单", "你好世界", "订单号123"],
            ["type1", "type2", "type3"],
            msg_kinds=[["text"], ["text"], ["image"]],
        )
        # results[i] = [keyword_match, msg_kind_match]。
        assert results[0] == [True, True]   # "我要取消订单" 含 订单，且 msg_kind in [text]
        assert results[1] == [False, True]  # "你好世界" 不含 订单
        assert results[2] == [True, False]  # "订单号123" 含 订单，但 msg_kind=image 不在白名单

    def test_cache_invalidation_after_new_rule(self):
        engine = RuleEngine(cache_capacity=8)
        engine.add_keyword_rule(["foo"], case_sensitive=False)
        first = engine.match_batch(["foo bar"], ["t"], msg_kinds=[["text"]])
        # rules=[foo]; "foo bar" 命中 foo。
        assert first[0] == [True]
        # 新增 bar 规则后旧缓存必须失效。
        engine.add_keyword_rule(["bar"], case_sensitive=False)
        # 此时 text="bar"：仅 bar 命中，foo 不命中。
        second = engine.match_batch(["bar"], ["t"], msg_kinds=[["text"]])
        assert second[0] == [False, True]


class TestIdempotencyStore:
    def test_claim_and_complete(self):
        store = IdempotencyStore(max_size=100, ttl_seconds=60)
        r: ClaimResult = store.claim("key1")
        assert r.claimed is True
        assert r.generation > 0
        # 重复 claim 应返回 already_processing
        r2 = store.claim("key1")
        assert r2.claimed is False
        assert r2.was_completed is False
        # 用 generation 完成
        assert store.complete("key1", r.generation) is True
        # 完成后再 claim → already_completed
        r3 = store.claim("key1")
        assert r3.claimed is False
        assert r3.was_completed is True

    def test_complete_with_wrong_generation_is_rejected(self):
        store = IdempotencyStore()
        r = store.claim("k")
        # 错误 generation 不可完成
        assert store.complete("k", r.generation + 999) is False
        assert store.is_completed("k") is False

    def test_release_with_wrong_generation_is_noop(self):
        store = IdempotencyStore()
        r = store.claim("k")
        store.release("k", r.generation + 1)
        assert store.is_seen("k") is True
        store.release("k", r.generation)
        assert store.is_seen("k") is False

    def test_claim_batch(self):
        store = IdempotencyStore()
        keys = ["k1", "k2", "k1"]
        results = store.claim_batch(keys)
        # 第一个 = (k1, True, gen1)；第二个 = (k2, True, gen2)；第三个 = (k1, False, gen1 或更新)
        assert results[0][1] is True
        assert results[1][1] is True
        assert results[2][1] is False

    def test_max_size_zero_rejected(self):
        with pytest.raises(ValueError):
            IdempotencyStore(max_size=0, ttl_seconds=60)


class TestRateLimiter:
    def test_limiter_creation(self):
        limiter = SlidingWindowRateLimiter(max_per_window=30, window_seconds=60.0)
        assert limiter.get_max_per_window() == 30
        assert limiter.get_window_seconds() == 60.0

    def test_allows_within_limit(self):
        limiter = SlidingWindowRateLimiter(max_per_window=5, window_seconds=60.0)
        for i in range(5):
            r: RateLimitResult = limiter.check("dingtalk", f"user{i}")
            assert r.allowed is True

    def test_blocks_over_limit(self):
        limiter = SlidingWindowRateLimiter(max_per_window=3, window_seconds=60.0)
        for _ in range(3):
            assert limiter.check("dingtalk", "user1").allowed is True
        r = limiter.check("dingtalk", "user1")
        assert r.allowed is False
        assert r.reason == "rate_limit"

    def test_different_sources_independent(self):
        limiter = SlidingWindowRateLimiter(max_per_window=1, window_seconds=60.0)
        assert limiter.check("dingtalk", "u1").allowed is True
        assert limiter.check("dingtalk", "u1").allowed is False
        assert limiter.check("dingtalk", "u2").allowed is True

    def test_batch_check(self):
        limiter = SlidingWindowRateLimiter(max_per_window=2, window_seconds=60.0)
        results = limiter.check_batch(
            [("dingtalk", "u1"), ("dingtalk", "u2"), ("dingtalk", "u1")]
        )
        assert len(results) == 3
        # 每个 source 各自独立限流；u1 在 batch 内两次都未越限 (max=2)。
        assert results[0].allowed is True
        assert results[1].allowed is True
        assert results[2].allowed is True
        # 在 batch 外再发一次，应越限。
        blocked = limiter.check("dingtalk", "u1")
        assert blocked.allowed is False

    def test_invalid_window_rejected(self):
        with pytest.raises(ValueError):
            SlidingWindowRateLimiter(max_per_window=10, window_seconds=0.0)
        with pytest.raises(ValueError):
            SlidingWindowRateLimiter(max_per_window=10, window_seconds=float("inf"))
        with pytest.raises(ValueError):
            SlidingWindowRateLimiter(max_per_window=0, window_seconds=60.0)


class TestCircuitBreaker:
    def test_breaker_creation(self):
        cb = CircuitBreaker(
            name="t",
            failure_threshold=3,
            success_threshold=2,
            recovery_timeout_secs=10.0,
        )
        assert cb.name == "t"  # name 是属性而非方法
        assert cb.failure_threshold() == 3
        assert cb.success_threshold() == 2
        assert cb.recovery_timeout_secs() == 10.0

    @pytest.mark.asyncio
    async def test_opens_after_failures(self):
        cb = CircuitBreaker(name="t", failure_threshold=2, success_threshold=1, recovery_timeout_secs=60.0)
        for _ in range(2):
            await cb.record_failure()
        allowed, state = await cb.can_proceed()
        assert allowed is False
        assert state == "OPEN"

    @pytest.mark.asyncio
    async def test_half_open_limit_caps_probes(self):
        cb = CircuitBreaker(
            name="t",
            failure_threshold=1,
            success_threshold=2,
            recovery_timeout_secs=0.0,
            half_open_limit=1,
        )
        await cb.record_failure()
        allowed, state = await cb.can_proceed()
        assert allowed is True and state == "HALF_OPEN"
        # 第二次进入 half_open 应被限流。
        allowed, state = await cb.can_proceed()
        assert allowed is False and state == "TOO_MANY_PROBES"

    def test_invalid_threshold_rejected(self):
        with pytest.raises(ValueError):
            CircuitBreaker(name="t", failure_threshold=0)
        with pytest.raises(ValueError):
            CircuitBreaker(name="t", success_threshold=0)
        # 非有限 / 负数应当被拒绝；0 是合法值（等价于立即进入 HALF_OPEN）。
        with pytest.raises(ValueError):
            CircuitBreaker(name="t", recovery_timeout_secs=float("nan"))
        with pytest.raises(ValueError):
            CircuitBreaker(name="t", recovery_timeout_secs=-0.5)

    def test_registry_reuses_instance(self):
        reg = CircuitBreakerRegistry(failure_threshold=3, success_threshold=1, recovery_timeout_secs=30.0)
        a = reg.get_or_create("a")
        b = reg.get_or_create("a")
        c = reg.get_or_create("b")
        assert a.name == b.name == "a"
        assert c.name == "b"
        assert reg.len() == 2


class TestEnvelope:
    def test_envelope_roundtrip(self):
        env = Envelope(
            id="e1",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot1",
            msg_kind="text",
            text="hello",
        )
        assert env.id == "e1"
        assert env.type_ == "dingtalk.message"
        assert env.source_key() == "dingtalk:bot1"

    def test_envelope_id_is_uuid_v4(self):
        env = Envelope()
        # 32 位 hex，符合 uuid::Uuid::new_v4().simple() 形式。
        assert len(env.id) == 32
        assert all(c in "0123456789abcdef" for c in env.id)

    def test_envelope_json_roundtrip(self):
        env = Envelope(id="x", type_="t", text="hi")
        data = env.to_json()
        parsed = Envelope.from_json(data)
        assert parsed.id == env.id
        assert parsed.type_ == env.type_
        assert parsed.text == env.text

    def test_invalid_json_raises(self):
        with pytest.raises(ValueError):
            Envelope.from_json("not-json")


class TestFactories:
    def test_create_factories_return_objects(self):
        assert create_rule_engine(64) is not None
        assert create_idempotency_store(64, 60) is not None
        assert create_rate_limiter(10, 60.0) is not None
        assert create_circuit_breaker("t", 3, 1, 30.0) is not None
        assert create_circuit_breaker_registry(3, 1, 30.0) is not None
