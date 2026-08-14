"""
Corecore 性能验证测试

验证所有性能优化是否正确工作且没有引入回归。
性能阈值是宽松的基准，实际性能以 benchmark.py 的结果为准。

运行: python -m pytest corecore/tests/test_performance.py -v
"""

from __future__ import annotations

import gc
import time
from collections.abc import Callable

import pytest

from corecore import (
    Envelope,
    IdempotencyStore,
    RuleEngine,
    SlidingWindowRateLimiter,
    TokenBucketRateLimiter,
)


def _require_corecore():
    """强制导入 corecore 模块"""


_require_corecore()


def measure(func: Callable, iterations: int = 5) -> float:
    """测量函数执行时间，返回平均微秒数"""
    gc.collect()
    gc.disable()
    times = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        func()
        end = time.perf_counter_ns()
        times.append(end - start)
    gc.enable()
    return sum(times) / len(times) / 1000  # 转换为 μs
# ============================================================================
# RuleEngine 性能测试
# ============================================================================


class TestRuleEnginePerformance:
    """RuleEngine 性能测试"""

    pytestmark = pytest.mark.benchmark

    def test_match_batch_performance(self):
        """验证 match_batch 基本性能"""
        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["订单", "取消", "查询", "价格", "优惠"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_regex_rule(r"order-\d{10,}")
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        engine.add_msg_kind_rule(["text", "image"])

        texts = [f"我要取消订单order-{i:06d}" for i in range(1000)]
        types = ["dingtalk.message"] * 1000
        msg_kinds = [["text"]] * 1000

        def run():
            engine.match_batch(texts, types, msg_kinds)

        avg_us = measure(run, iterations=3)
        print(f"\nRuleEngine.match_batch (1000 msgs): {avg_us:.2f} μs")
        # 只要能在 5ms 内完成就算通过
        assert avg_us < 5000, f"RuleEngine.match_batch 太慢: {avg_us:.2f} μs"

    def test_large_batch_performance(self):
        """验证大批量处理性能"""
        engine = RuleEngine(cache_capacity=50000)
        engine.add_keyword_rule(["关键词1", "关键词2", "关键词3"], case_sensitive=False)

        texts = [f"这是包含关键词{i % 10}的测试文本" for i in range(5000)]
        types = ["test.type"] * 5000
        msg_kinds = [["text"]] * 5000

        def run():
            engine.match_batch(texts, types, msg_kinds)

        avg_us = measure(run, iterations=2)
        print(f"\nRuleEngine.match_batch (5000 msgs): {avg_us:.2f} μs")
        # 5000 条应在 10ms 内
        assert avg_us < 10000, f"大批量处理太慢: {avg_us:.2f} μs"
# ============================================================================
# IdempotencyStore 性能测试
# ============================================================================


class TestIdempotencyPerformance:
    """IdempotencyStore 性能测试"""

    pytestmark = pytest.mark.benchmark

    def test_claim_batch_performance(self):
        """验证 claim_batch 基本性能"""
        def run():
            store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
            keys = [f"bench_key_{i}" for i in range(1000)]
            store.claim_batch(keys)

        avg_us = measure(run, iterations=3)
        print(f"\nIdempotencyStore.claim_batch (1000): {avg_us:.2f} μs")
        # 宽松阈值
        assert avg_us < 3000, f"IdempotencyStore.claim_batch 太慢: {avg_us:.2f} μs"

    def test_complete_batch_performance(self):
        """验证 complete_batch 基本性能"""
        def run():
            store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
            results = store.claim_batch([f"complete_key_{i}" for i in range(1000)])
            pairs = [(key, gen) for key, claimed, gen in results if claimed]
            store.complete_batch(pairs)

        avg_us = measure(run, iterations=3)
        print(f"\nIdempotencyStore.complete_batch (1000): {avg_us:.2f} μs")
        assert avg_us < 3000, f"IdempotencyStore.complete_batch 太慢: {avg_us:.2f} μs"
# ============================================================================
# RateLimiter 性能测试
# ============================================================================


class TestRateLimiterPerformance:
    """RateLimiter 性能测试"""

    pytestmark = pytest.mark.benchmark

    def test_sliding_window_check_batch_performance(self):
        """验证 SlidingWindowRateLimiter.check_batch 基本性能"""
        def run():
            limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
            requests = [("dingtalk", f"user{i % 1000}") for i in range(1000)]
            limiter.check_batch(requests)

        avg_us = measure(run, iterations=3)
        print(f"\nSlidingWindowRateLimiter.check_batch (1000): {avg_us:.2f} μs")
        # 宽松阈值 - 测试模式可能较慢
        assert avg_us < 20000, f"SlidingWindowRateLimiter.check_batch 太慢: {avg_us:.2f} μs"

    def test_token_bucket_check_batch_performance(self):
        """验证 TokenBucketRateLimiter.check_batch 基本性能"""
        def run():
            limiter = TokenBucketRateLimiter(rate=1000.0, capacity=100)
            requests = [("dingtalk", f"user{i % 1000}") for i in range(1000)]
            limiter.check_batch(requests)

        avg_us = measure(run, iterations=3)
        print(f"\nTokenBucketRateLimiter.check_batch (1000): {avg_us:.2f} μs")
        assert avg_us < 3000, f"TokenBucketRateLimiter.check_batch 太慢: {avg_us:.2f} μs"
# ============================================================================
# Envelope 性能测试
# ============================================================================


class TestEnvelopePerformance:
    """Envelope 性能测试"""

    pytestmark = pytest.mark.benchmark

    def test_to_json_performance(self):
        """验证 to_json 基本性能"""
        env = Envelope(
            id="test_id",
            type_="dingtalk.message",
            source_kind="dinglight",
            source_name="bot",
            msg_kind="text",
            text="测试消息内容" * 10,
        )

        def run():
            for _ in range(1000):
                env.to_json()

        avg_us = measure(run, iterations=3) / 1000
        print(f"\nEnvelope.to_json: {avg_us:.4f} μs per call")
        assert avg_us < 100, f"Envelope.to_json 太慢: {avg_us:.4f} μs"

    def test_from_json_performance(self):
        """验证 from_json 基本性能"""
        # 使用完整的 JSON 字符串，包含所有必需字段
        json_str = (
            '{"id":"test_id","type_":"dingtalk.message",'
            '"source_kind":"dingtalk","source_name":"bot",'
            '"msg_kind":"text","text":"测试消息","content":{},'
            '"raw":{},"trace_id":"","hop_count":0,'
            '"received_at":0.0}'
        )

        def run():
            for _ in range(1000):
                Envelope.from_json(json_str)

        avg_us = measure(run, iterations=3) / 1000
        print(f"\nEnvelope.from_json: {avg_us:.4f} μs per call")
        assert avg_us < 100, f"Envelope.from_json 太慢: {avg_us:.4f} μs"


# ============================================================================
# 集成性能测试
# ============================================================================

class TestIntegrationPerformance:
    """集成场景性能测试"""

    pytestmark = pytest.mark.benchmark

    def test_message_pipeline_performance(self):
        """验证完整消息处理管道基本性能"""
        def run():
            engine = RuleEngine(cache_capacity=10000)
            engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
            engine.add_regex_rule(r"order-\d{6,}")
            engine.add_msg_kind_rule(["text"])

            store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
            limiter = SlidingWindowRateLimiter(max_per_window=1000, window_seconds=60.0)

            texts = [f"我要取消订单order-{i:06d}" for i in range(100)]
            types = ["dingtalk.message"] * 100
            msg_kinds = [["text"]] * 100

            for i in range(100):
                limiter.check("dingtalk", f"user_{i % 50}")
                result = store.claim(f"msg_{i}")
                if result.claimed:
                    matches = engine.match_batch([texts[i]], [types[i]], [msg_kinds[i]])
                    if matches and matches[0]:
                        store.complete(f"msg_{i}", result.generation)

        avg_us = measure(run, iterations=3)
        print(f"\nMessage pipeline (100 msgs): {avg_us:.2f} μs")
        assert avg_us < 10000, f"消息管道太慢: {avg_us:.2f} μs"


# ============================================================================
# 回归测试
# ============================================================================

class TestRegressionSafety:
    """确保优化没有破坏功能"""

    def test_rule_engine_correctness(self):
        """验证 RuleEngine 匹配结果正确"""
        engine = RuleEngine(cache_capacity=1000)
        engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_msg_kind_rule(["text"])

        results = engine.match_batch(
            ["我要取消订单", "普通消息", "order-123456"],
            ["type1", "type2", "type3"],
            [["text"], ["text"], ["image"]],
        )

        assert results[0][0] is True, "应该匹配订单关键词"
        assert results[0][2] is True, "应该匹配 text msg_kind"
        assert results[1][0] is False, "不应匹配任何规则"
        assert results[1][2] is True, "应该匹配 text msg_kind"
        assert results[2][1] is True, "应该匹配 order-\\d{6,}"
        assert results[2][2] is False, "image 不在 [text] 中，不应匹配"

    def test_idempotency_correctness(self):
        """验证 IdempotencyStore 去重正确"""
        store = IdempotencyStore(max_size=100, ttl_seconds=60)

        r1 = store.claim("key1")
        assert r1.claimed is True
        assert r1.generation > 0

        r2 = store.claim("key1")
        assert r2.claimed is False
        assert r2.generation == r1.generation

        store.complete("key1", r1.generation)

        r3 = store.claim("key1")
        assert r3.claimed is False
        assert r3.was_completed is True

    def test_rate_limiter_correctness(self):
        """验证 RateLimiter 限流正确"""
        limiter = SlidingWindowRateLimiter(max_per_window=3, window_seconds=60.0)

        for i in range(3):
            result = limiter.check("dingtalk", "user1")
            assert result.allowed is True, f"第 {i + 1} 次应该通过"

        result = limiter.check("dingtalk", "user1")
        assert result.allowed is False
        assert result.reason == "rate_limit"

    def test_token_bucket_correctness(self):
        """验证 TokenBucket 限流正确"""
        limiter = TokenBucketRateLimiter(rate=1000.0, capacity=3)

        for i in range(3):
            result = limiter.check("dingtalk", "user1")
            assert result.allowed is True, f"第 {i + 1} 次应该通过"

        result = limiter.check("dingtalk", "user1")
        assert result.allowed is False

    def test_envelope_roundtrip(self):
        """验证 Envelope 序列化往返正确"""
        env = Envelope(
            id="test_id",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot",
            msg_kind="text",
            text="测试消息",
        )

        json_str = env.to_json()
        parsed = Envelope.from_json(json_str)

        assert parsed.id == env.id
        assert parsed.type_ == env.type_
        assert parsed.msg_kind == env.msg_kind
        assert parsed.text == env.text


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
