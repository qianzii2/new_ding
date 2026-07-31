"""
Corecore 性能基准测试

运行: python -m corecore.benchmarks.benchmark
"""

from __future__ import annotations

import gc
import time
from dataclasses import dataclass


@dataclass
class BenchmarkResult:
    """基准测试结果"""
    name: str
    mean_us: float
    ops_per_sec: float
    improvement_pct: float | None = None


def run_benchmark(name: str, func, iterations: int = 5, warmup: int = 2) -> BenchmarkResult:
    """运行基准测试并返回结果"""
    # Warmup
    for _ in range(warmup):
        func()

    gc.collect()
    gc.disable()
    times = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        func()
        end = time.perf_counter_ns()
        times.append(end - start)
    gc.enable()

    avg_ns = sum(times) / len(times)
    avg_us = avg_ns / 1000
    ops_per_sec = 1_000_000_000 / avg_ns

    return BenchmarkResult(
        name=name,
        mean_us=avg_us,
        ops_per_sec=ops_per_sec
    )


class TestRuleEngineBenchmark:
    """RuleEngine 性能基准"""

    def test_match_text_simple(self):
        """测试 match_text 性能"""
        from corecore import RuleEngine

        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["订单", "取消", "查询", "价格", "优惠"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_regex_rule(r"order-\d{10,}")
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        engine.add_msg_kind_rule(["text", "image"])

        texts = ["我要取消订单123456"] * 1000
        types = ["dingtalk.message"] * 1000
        msg_kinds = [["text"]] * 1000

        def run_match():
            for _ in range(10):
                engine.match_batch(texts, types, msg_kinds)

        result = run_benchmark("RuleEngine.match_batch (1000x10)", run_match)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result

    def test_cache_hit_performance(self):
        """测试缓存命中性能"""
        from corecore import RuleEngine

        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["测试"], case_sensitive=False)

        texts = ["这是测试文本"] * 100
        types = ["type"] * 100
        msg_kinds = [["text"]] * 100

        # 预热缓存
        engine.match_batch(texts[:10], types[:10], msg_kinds[:10])

        def run_cached():
            engine.match_batch(texts, types, msg_kinds)

        result = run_benchmark("RuleEngine (cached 100 msgs)", run_cached)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result


class TestIdempotencyBenchmark:
    """IdempotencyStore 性能基准"""

    def test_claim_batch(self):
        """测试批量 claim 性能"""
        from corecore import IdempotencyStore

        def run_claim():
            store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
            keys = [f"batch_key_{i}" for i in range(1000)]
            store.claim_batch(keys)

        result = run_benchmark("IdempotencyStore.claim_batch (1000)", run_claim)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result

    def test_complete_batch(self):
        """测试批量 complete 性能"""
        from corecore import IdempotencyStore

        def run_complete():
            store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
            results = store.claim_batch([f"complete_key_{i}" for i in range(1000)])
            pairs = [(key, gen) for key, claimed, gen in results if claimed]
            store.complete_batch(pairs)

        result = run_benchmark("IdempotencyStore.complete_batch (1000)", run_complete)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result


class TestRateLimiterBenchmark:
    """RateLimiter 性能基准"""

    def test_check_batch(self):
        """测试批量 check 性能"""
        from corecore import SlidingWindowRateLimiter

        def run_check():
            limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
            requests = [("dingtalk", f"user{i % 1000}") for i in range(1000)]
            for _ in range(10):
                limiter.check_batch(requests)

        result = run_benchmark("SlidingWindowRateLimiter.check_batch (1000x10)", run_check)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result


class TestEnvelopeBenchmark:
    """Envelope 性能基准"""

    def test_to_json(self):
        """测试序列化性能"""
        from corecore import Envelope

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

        result = run_benchmark("Envelope.to_json (10000)", run_to_json)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result

    def test_from_json(self):
        """测试反序列化性能"""
        from corecore import Envelope

        json_str = (
            '{"id":"test_id","type":"dingtalk.message",'
            '"source_kind":"dingtalk","source_name":"bot",'
            '"msg_kind":"text","text":"测试消息"}'
        )

        def run_from_json():
            for _ in range(10000):
                Envelope.from_json(json_str)

        result = run_benchmark("Envelope.from_json (10000)", run_from_json)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} ops/s)")
        return result


class TestIntegrationBenchmark:
    """集成场景基准测试"""

    def test_message_processing_pipeline(self):
        """模拟消息处理管道性能"""
        from corecore import IdempotencyStore, RuleEngine, SlidingWindowRateLimiter

        def run_pipeline():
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

        result = run_benchmark("Message pipeline (100 msgs)", run_pipeline)
        print(f"\n{result.name}: {result.mean_us:.2f} μs ({result.ops_per_sec:.0f} runs/s)")
        return result


def run_all_benchmarks():
    """运行所有基准测试"""
    print("=" * 70)
    print("Corecore 性能基准测试")
    print("=" * 70)

    results = []

    # RuleEngine
    print("\n\nRuleEngine 基准测试")
    print("-" * 70)
    t = TestRuleEngineBenchmark()
    results.append(("RuleEngine.match", t.test_match_text_simple()))
    results.append(("RuleEngine.cache", t.test_cache_hit_performance()))

    # Idempotency
    print("\n\nIdempotencyStore 基准测试")
    print("-" * 70)
    t = TestIdempotencyBenchmark()
    results.append(("Idempotency.claim_batch", t.test_claim_batch()))
    results.append(("Idempotency.complete_batch", t.test_complete_batch()))

    # RateLimiter
    print("\n\nSlidingWindowRateLimiter 基准测试")
    print("-" * 70)
    t = TestRateLimiterBenchmark()
    results.append(("RateLimiter.check_batch", t.test_check_batch()))

    # Envelope
    print("\n\nEnvelope 基准测试")
    print("-" * 70)
    t = TestEnvelopeBenchmark()
    results.append(("Envelope.to_json", t.test_to_json()))
    results.append(("Envelope.from_json", t.test_from_json()))

    # Integration
    print("\n\n集成场景基准测试")
    print("-" * 70)
    t = TestIntegrationBenchmark()
    results.append(("Pipeline.100msgs", t.test_message_processing_pipeline()))

    # 摘要
    print("\n\n" + "=" * 70)
    print("基准测试结果摘要")
    print("=" * 70)
    print(f"{'名称':<30} {'平均(μs)':<12} {'Ops/sec':<15}")
    print("-" * 70)
    for name, result in sorted(results, key=lambda x: x[1].mean_us):
        print(f"{name:<30} {result.mean_us:>10.2f} μs  {result.ops_per_sec:>12.0f}")
    print("=" * 70)


if __name__ == "__main__":
    run_all_benchmarks()
