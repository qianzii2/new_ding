"""
Corecore 性能基准测试

运行: pytest corecore/tests/benchmark_core.py -v
"""

from __future__ import annotations

import gc
import time

from corecore import (
    Envelope,
    IdempotencyStore,
    RuleEngine,
    SlidingWindowRateLimiter,
)


def _require_corecore():
    """强制导入 corecore 模块"""


_require_corecore()


def benchmark(name: str, iterations: int, func, *args, **kwargs):
    """运行基准测试并返回结果"""
    gc.collect()
    times = []
    for _ in range(iterations):
        gc.disable()
        start = time.perf_counter_ns()
        func(*args, **kwargs)
        end = time.perf_counter_ns()
        gc.enable()
        times.append(end - start)

    avg_ns = sum(times) / len(times)
    min_ns = min(times)
    max_ns = max(times)

    print(f"\n{name}:")
    print(f"  迭代次数: {iterations}")
    print(f"  平均: {avg_ns / 1000:.2f} μs ({avg_ns / 1_000_000:.2f} ms)")
    print(f"  最小: {min_ns / 1000:.2f} μs ({min_ns / 1_000_000:.2f} ms)")
    print(f"  最大: {max_ns / 1000:.2f} μs ({max_ns / 1_000_000:.2f} ms)")
    return avg_ns


class TestRuleEngineBenchmark:
    """RuleEngine 性能基准"""

    def test_match_text_simple(self):
        """测试 match_text 性能"""
        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["订单", "取消", "查询"], case_sensitive=False)
        engine.add_keyword_rule(["价格", "优惠"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_regex_rule(r"order-\d{10,}")
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        engine.add_msg_kind_rule(["text", "image"])

        texts = ["我要取消订单123456", "查询订单order-123456", "订单号9876543210", "没有匹配的文本"]
        types = ["dingtalk.message"] * len(texts)

        def run_match():
            for _ in range(1000):
                engine.match_batch(texts, types)

        return benchmark("RuleEngine.match_batch (1000次x4条)", 5, run_match)

    def test_cache_hit_performance(self):
        """测试缓存命中性能"""
        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["测试"], case_sensitive=False)

        texts = ["这是测试文本"] * 100
        types = ["type"] * 100

        # 预热缓存
        engine.match_batch(texts[:10], types[:10])

        def run_cached():
            for _ in range(10000):
                engine.match_batch(texts, types)

        return benchmark("RuleEngine.match_batch (缓存命中, 10000次x100条)", 3, run_cached)


class TestIdempotencyBenchmark:
    """IdempotencyStore 性能基准"""

    def test_claim_single(self):
        """测试单次 claim 性能"""
        store = IdempotencyStore(max_size=100000, ttl_seconds=3600)

        def run_claim():
            for i in range(10000):
                key = f"bench_key_{i % 10000}"
                store.claim(key)

        return benchmark("IdempotencyStore.claim (10000次)", 5, run_claim)

    def test_claim_batch(self):
        """测试批量 claim 性能"""
        store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
        keys = [f"batch_key_{i}" for i in range(1000)]

        def run_claim_batch():
            for _ in range(100):
                store.claim_batch(keys)

        return benchmark("IdempotencyStore.claim_batch (1000键x100次)", 5, run_claim_batch)

    def test_complete_batch(self):
        """测试批量 complete 性能"""
        store = IdempotencyStore(max_size=100000, ttl_seconds=3600)

        # 先 claim 所有键
        results = store.claim_batch([f"complete_key_{i}" for i in range(1000)])
        pairs = [(key, gen) for key, claimed, gen in results if claimed]

        def run_complete_batch():
            for _ in range(100):
                store.complete_batch(pairs)

        return benchmark("IdempotencyStore.complete_batch (1000键x100次)", 5, run_complete_batch)


class TestRateLimiterBenchmark:
    """RateLimiter 性能基准"""

    def test_check_single(self):
        """测试单次 check 性能"""
        limiter = SlidingWindowRateLimiter(max_per_window=100, window_seconds=60.0)

        def run_check():
            for i in range(10000):
                kind, name = "dingtalk", f"user{i % 100}"
                limiter.check(kind, name)

        return benchmark("SlidingWindowRateLimiter.check (10000次)", 5, run_check)

    def test_check_batch(self):
        """测试批量 check 性能"""
        limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
        requests = [("dingtalk", f"user{i % 1000}") for i in range(100)]

        def run_check_batch():
            for _ in range(100):
                limiter.check_batch(requests)

        return benchmark("SlidingWindowRateLimiter.check_batch (100请求x100次)", 5, run_check_batch)


class TestEnvelopeBenchmark:
    """Envelope 性能基准"""

    def test_create_envelope(self):
        """测试创建 Envelope 性能"""
        def run_create():
            for i in range(10000):
                Envelope(
                    id=f"env_{i}",
                    type_="dingtalk.message",
                    source_kind="dingtalk",
                    source_name="bot",
                    msg_kind="text",
                    text="测试消息内容",
                )

        return benchmark("Envelope 创建 (10000次)", 5, run_create)

    def test_to_json(self):
        """测试序列化性能"""
        env = Envelope(
            id="test_id",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot",
            msg_kind="text",
            text="测试消息内容" * 10,
        )

        def run_to_json():
            for _ in range(10000):
                env.to_json()

        return benchmark("Envelope.to_json (10000次)", 5, run_to_json)

    def test_from_json(self):
        """测试反序列化性能"""
        json_str = (
            '{"id":"test_id","type":"dingtalk.message",'
            '"source_kind":"dingtalk","source_name":"bot",'
            '"msg_kind":"text","text":"测试消息"}'
        )

        def run_from_json():
            for _ in range(10000):
                Envelope.from_json(json_str)

        return benchmark("Envelope.from_json (10000次)", 5, run_from_json)


class TestIntegrationBenchmark:
    """集成场景基准测试"""

    def test_message_processing_pipeline(self):
        """模拟消息处理管道性能"""
        engine = RuleEngine(cache_capacity=10000)
        store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
        limiter = SlidingWindowRateLimiter(max_per_window=1000, window_seconds=60.0)

        engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_msg_kind_rule(["text"])

        texts = [f"我要取消订单order-{i:06d}" for i in range(100)]
        types = ["dingtalk.message"] * 100
        msg_kinds = [["text"]] * 100

        def run_pipeline():
            for i in range(100):
                text = texts[i % 100]
                source = f"user_{i % 50}"

                # 1. 限流检查
                limiter.check("dingtalk", source)

                # 2. 幂等检查
                key = f"msg_{source}_{i}"
                result = store.claim(key)
                if not result.claimed:
                    continue

                # 3. 规则匹配
                matches = engine.match_batch([text], [types[0]], [msg_kinds[0]])

                # 4. 完成处理
                if matches and matches[0]:
                    store.complete(key, result.generation)

        return benchmark("消息处理管道 (100次完整流程)", 5, run_pipeline)


def run_all_benchmarks():
    """运行所有基准测试并返回结果摘要"""
    print("=" * 60)
    print("Corecore 性能基准测试")
    print("=" * 60)

    results = {}

    # RuleEngine
    print("\n\n" + "=" * 60)
    print("RuleEngine 基准测试")
    print("=" * 60)
    t = TestRuleEngineBenchmark()
    results['rule_match_batch'] = t.test_match_text_simple()
    results['rule_cache_hit'] = t.test_cache_hit_performance()

    # Idempotency
    print("\n\n" + "=" * 60)
    print("IdempotencyStore 基准测试")
    print("=" * 60)
    t = TestIdempotencyBenchmark()
    results['idempotency_claim'] = t.test_claim_single()
    results['idempotency_claim_batch'] = t.test_claim_batch()
    results['idempotency_complete_batch'] = t.test_complete_batch()

    # RateLimiter
    print("\n\n" + "=" * 60)
    print("RateLimiter 基准测试")
    print("=" * 60)
    t = TestRateLimiterBenchmark()
    results['rate_limiter_check'] = t.test_check_single()
    results['rate_limiter_batch'] = t.test_check_batch()

    # Envelope
    print("\n\n" + "=" * 60)
    print("Envelope 基准测试")
    print("=" * 60)
    t = TestEnvelopeBenchmark()
    results['envelope_create'] = t.test_create_envelope()
    results['envelope_to_json'] = t.test_to_json()
    results['envelope_from_json'] = t.test_from_json()

    # Integration
    print("\n\n" + "=" * 60)
    print("集成场景基准测试")
    print("=" * 60)
    t = TestIntegrationBenchmark()
    results['pipeline'] = t.test_message_processing_pipeline()
    # 摘要
    print("\n\n" + "=" * 60)
    print("基准测试结果摘要 (平均时间，单位: μs)")
    print("=" * 60)
    for name, ns in sorted(results.items(), key=lambda x: x[1]):
        print(f"  {name}: {ns / 1000:.2f} μs")

    return results


if __name__ == "__main__":
    run_all_benchmarks()
