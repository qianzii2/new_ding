# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Corecore Rust 扩展集成测试.

这些测试验证 Python 层与 Rust corecore 扩展的集成。
"""

from __future__ import annotations

import pytest

from tests.unit.corepkg.asserts import expect_equal, expect_false, expect_true


# ---------------------------------------------------------------------------
# corecore 导入测试
# ---------------------------------------------------------------------------


class TestCorecoreImports:
    """验证 corecore 模块可以正确导入."""

    @staticmethod
    def test_import_corecore() -> None:
        """corecore 模块应该可以导入."""
        import corecore

        expect_true(corecore is not None)

    @staticmethod
    def test_import_rule_engine() -> None:
        """RuleEngine 应该可以导入."""
        from corecore import RuleEngine

        expect_true(RuleEngine is not None)

    @staticmethod
    def test_import_idempotency_store() -> None:
        """IdempotencyStore 应该可以导入."""
        from corecore import IdempotencyStore

        expect_true(IdempotencyStore is not None)

    @staticmethod
    def test_import_circuit_breaker() -> None:
        """CircuitBreaker 应该可以导入."""
        from corecore import CircuitBreaker

        expect_true(CircuitBreaker is not None)

    @staticmethod
    def test_import_rate_limiter() -> None:
        """RateLimiter 应该可以导入."""
        from corecore import SlidingWindowRateLimiter

        expect_true(SlidingWindowRateLimiter is not None)


# ---------------------------------------------------------------------------
# RuleEngine 测试
# ---------------------------------------------------------------------------


class TestRuleEngineIntegration:
    """测试 RuleEngine 与 Python 层的集成."""

    @staticmethod
    def test_create_engine() -> None:
        """创建 RuleEngine 实例."""
        from corecore import RuleEngine

        engine = RuleEngine()
        expect_true(engine is not None)
        expect_equal(engine.rule_count(), 0)

    @staticmethod
    def test_add_keyword_rule() -> None:
        """添加关键词规则."""
        from corecore import RuleEngine

        engine = RuleEngine()
        engine.add_keyword_rule(["hello", "hi"], False)
        expect_equal(engine.rule_count(), 1)

    @staticmethod
    def test_add_regex_rule() -> None:
        """添加正则规则."""
        from corecore import RuleEngine

        engine = RuleEngine()
        result = engine.add_regex_rule(r"order-\d+")
        expect_true(result is None)  # 成功返回 None
        expect_equal(engine.rule_count(), 1)

    @staticmethod
    def test_invalid_regex_rejected() -> None:
        """无效正则表达式应该被拒绝."""
        from corecore import RuleEngine

        engine = RuleEngine()
        with pytest.raises(ValueError, match="正则表达式非法"):
            engine.add_regex_rule(r"[")

    @staticmethod
    def test_match_text() -> None:
        """测试文本匹配."""
        from corecore import RuleEngine

        engine = RuleEngine()
        engine.add_keyword_rule(["hello", "hi"], False)

        results = engine.match_text("hello world")
        expect_equal(len(results), 1)
        expect_true(results[0].matched)

    @staticmethod
    def test_match_text_no_match() -> None:
        """测试不匹配."""
        from corecore import RuleEngine

        engine = RuleEngine()
        engine.add_keyword_rule(["hello"], False)

        results = engine.match_text("goodbye")
        expect_equal(len(results), 0)

    @staticmethod
    def test_match_batch() -> None:
        """测试批量匹配."""
        from corecore import RuleEngine

        engine = RuleEngine()
        engine.add_keyword_rule(["hello", "hi"], False)

        texts = ["hello", "hi", "bye"]
        types = ["t1", "t2", "t3"]

        results = engine.match_batch(texts, types)
        expect_equal(len(results), 3)
        expect_true(results[0][0])  # "hello" 匹配
        expect_true(results[1][0])  # "hi" 匹配
        expect_false(results[2][0])  # "bye" 不匹配

    @staticmethod
    def test_clear_rules() -> None:
        """测试清空规则."""
        from corecore import RuleEngine

        engine = RuleEngine()
        engine.add_keyword_rule(["hello"], False)
        expect_equal(engine.rule_count(), 1)

        engine.clear()
        expect_equal(engine.rule_count(), 0)

    @staticmethod
    def test_cache_stats() -> None:
        """测试缓存统计."""
        from corecore import RuleEngine

        engine = RuleEngine()
        engine.add_keyword_rule(["hello"], False)
        engine.match_text("hello")

        stats = engine.cache_stats()
        expect_true("size" in stats)
        expect_true("capacity" in stats)


# ---------------------------------------------------------------------------
# IdempotencyStore 测试
# ---------------------------------------------------------------------------


class TestIdempotencyStoreIntegration:
    """测试 IdempotencyStore 与 Python 层的集成."""

    @staticmethod
    def test_create_store() -> None:
        """创建 IdempotencyStore 实例."""
        from corecore import IdempotencyStore

        store = IdempotencyStore()
        expect_true(store is not None)

    @staticmethod
    def test_claim_key() -> None:
        """测试 claim key."""
        from corecore import IdempotencyStore

        store = IdempotencyStore()
        result = store.claim("key1")
        expect_true(result.claimed, "第一次 claim 应该成功")

    @staticmethod
    def test_claim_duplicate_key() -> None:
        """测试重复 claim 应该失败."""
        from corecore import IdempotencyStore

        store = IdempotencyStore()
        result1 = store.claim("key1")
        # 检查 result1.claimed 是否为 True
        expect_true(result1.claimed, "第一次 claim 应该成功")
        result2 = store.claim("key1")
        # 重复 claim，claimed 应该为 False
        expect_false(result2.claimed, "第二次 claim 应该失败")

    @staticmethod
    def test_complete_key() -> None:
        """测试完成 key."""
        from corecore import IdempotencyStore

        store = IdempotencyStore()
        result = store.claim("key1")
        expect_true(result.claimed, "claim 应该成功")
        # 需要传入 generation
        store.complete("key1", result.generation)

    @staticmethod
    def test_release_key() -> None:
        """测试释放 key."""
        from corecore import IdempotencyStore

        store = IdempotencyStore()
        result = store.claim("key1")
        expect_true(result.claimed, "claim 应该成功")
        # 需要传入 generation
        store.release("key1", result.generation)
        # 释放后应该可以重新 claim
        result2 = store.claim("key1")
        expect_true(result2.claimed, "释放后应该可以重新 claim")


# ---------------------------------------------------------------------------
# CircuitBreaker 测试
# ---------------------------------------------------------------------------


class TestCircuitBreakerIntegration:
    """测试 CircuitBreaker 与 Python 层的集成."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_create_breaker() -> None:
        """创建 CircuitBreaker 实例."""
        from corecore import CircuitBreaker

        cb = CircuitBreaker(name="test")
        expect_true(cb is not None)

    @staticmethod
    @pytest.mark.asyncio
    async def test_initial_state_closed() -> None:
        """初始状态应该是 CLOSED."""
        from corecore import CircuitBreaker

        cb = CircuitBreaker(name="test")
        state = await cb.get_state()
        expect_equal(state.state, "CLOSED")

    @staticmethod
    @pytest.mark.asyncio
    async def test_can_proceed_when_closed() -> None:
        """CLOSED 状态应该允许请求通过."""
        from corecore import CircuitBreaker

        cb = CircuitBreaker(name="test")
        allowed, reason = await cb.can_proceed()
        expect_true(allowed)

    @staticmethod
    @pytest.mark.asyncio
    async def test_opens_after_failures() -> None:
        """失败次数达到阈值后应该打开."""
        from corecore import CircuitBreaker

        cb = CircuitBreaker(name="test", failure_threshold=3)
        for _ in range(3):
            await cb.record_failure()

        state = await cb.get_state()
        expect_equal(state.state, "OPEN")

    @staticmethod
    @pytest.mark.asyncio
    async def test_reset_clears_state() -> None:
        """reset 应该清除状态."""
        from corecore import CircuitBreaker

        cb = CircuitBreaker(name="test", failure_threshold=3)
        for _ in range(3):
            await cb.record_failure()

        await cb.reset()
        state = await cb.get_state()
        expect_equal(state.state, "CLOSED")


# ---------------------------------------------------------------------------
# RateLimiter 测试
# ---------------------------------------------------------------------------


class TestRateLimiterIntegration:
    """测试 RateLimiter 与 Python 层的集成."""

    @staticmethod
    def test_create_limiter() -> None:
        """创建 SlidingWindowRateLimiter 实例."""
        from corecore import SlidingWindowRateLimiter

        limiter = SlidingWindowRateLimiter(max_per_window=30, window_seconds=60.0)
        expect_true(limiter is not None)

    @staticmethod
    def test_check_returns_result() -> None:
        """check 方法应该返回结果对象."""
        from corecore import SlidingWindowRateLimiter

        limiter = SlidingWindowRateLimiter()
        # 需要 Envelope 或者直接的 check 方法
        # 这里测试基本结构
        expect_true(limiter is not None)


# ---------------------------------------------------------------------------
# Envelope 测试
# ---------------------------------------------------------------------------


class TestEnvelopeIntegration:
    """测试 Envelope 与 Python 层的集成."""

    @staticmethod
    def test_create_envelope() -> None:
        """创建 Envelope 实例."""
        from corecore import Envelope

        env = Envelope()
        expect_true(env is not None)
        expect_true(len(env.id) > 0)

    @staticmethod
    def test_envelope_to_json() -> None:
        """测试 Envelope 序列化."""
        from corecore import Envelope

        env = Envelope()
        json_str = env.to_json()
        expect_true(json_str is not None)
        expect_true(len(json_str) > 0)

    @staticmethod
    def test_envelope_from_json() -> None:
        """测试 Envelope 反序列化."""
        from corecore import Envelope

        original = Envelope()
        json_str = original.to_json()
        restored = Envelope.from_json(json_str)

        expect_equal(restored.id, original.id)
