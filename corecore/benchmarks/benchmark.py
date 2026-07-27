"""
Corecore 性能基准测试

用于测量和跟踪核心模块的性能改进。
运行: python -m pytest corecore/benchmarks/benchmark.py -v --benchmark-min=100
"""

import time
import asyncio
from typing import List, Tuple
from statistics import mean, stdev


def benchmark(name: str, func, iterations: int = 1000, warmup: int = 100) -> dict:
    """运行基准测试并返回统计结果"""
    # 预热
    for _ in range(warmup):
        func()

    # 实际测量
    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        func()
        elapsed = (time.perf_counter() - start) * 1000  # ms
        times.append(elapsed)

    return {
        "name": name,
        "iterations": iterations,
        "mean_ms": round(mean(times), 4),
        "min_ms": round(min(times), 4),
        "max_ms": round(max(times), 4),
        "stdev_ms": round(stdev(times), 4) if len(times) > 1 else 0,
        "ops_per_sec": round(iterations / (sum(times) / 1000)),
    }


def print_benchmark_result(result: dict):
    """格式化打印基准结果"""
    print(f"\n{'='*60}")
    print(f"Benchmark: {result['name']}")
    print(f"{'='*60}")
    print(f"  Iterations:    {result['iterations']}")
    print(f"  Mean:          {result['mean_ms']:.4f} ms")
    print(f"  Min:           {result['min_ms']:.4f} ms")
    print(f"  Max:           {result['max_ms']:.4f} ms")
    print(f"  StdDev:        {result['stdev_ms']:.4f} ms")
    print(f"  Ops/sec:       {result['ops_per_sec']:,}")
    return result["mean_ms"]


def benchmark_rule_engine():
    """RuleEngine 基准测试"""
    from corecore import RuleEngine

    engine = RuleEngine(cache_capacity=10000)
    engine.add_keyword_rule(["订单", "取消", "查询", "退款"], case_sensitive=False)
    engine.add_keyword_rule(["紧急", "重要", "优先"], case_sensitive=False)
    engine.add_regex_rule(r"order-\d{6,}")
    engine.add_regex_rule(r"refund-\d+")
    engine.add_type_rule("dingtalk.*")
    engine.add_type_rule("erp.**")
    engine.add_msg_kind_rule(["text", "image"])

    # 预填充缓存
    test_texts = [
        "我想取消订单",
        "查询订单状态",
        "order-123456",
        "紧急退款申请",
        "你好世界",
    ]
    for t in test_texts:
        engine.match_text(t)

    def run():
        for text in test_texts:
            engine.match_text(text)

    return run


def benchmark_rule_engine_batch():
    """RuleEngine 批量匹配基准测试"""
    from corecore import RuleEngine

    engine = RuleEngine(cache_capacity=50000)
    engine.add_keyword_rule(["订单", "取消", "查询", "退款"], case_sensitive=False)
    engine.add_keyword_rule(["紧急", "重要", "优先"], case_sensitive=False)
    engine.add_regex_rule(r"order-\d{6,}")
    engine.add_regex_rule(r"refund-\d+")
    engine.add_type_rule("dingtalk.*")
    engine.add_type_rule("erp.**")
    engine.add_msg_kind_rule(["text", "image"])

    # 生成大量测试数据
    texts = [f"测试消息{i}取消订单{i}" for i in range(1000)]
    types = ["dingtalk.message"] * 1000

    def run():
        engine.match_batch(texts, types)

    return run


def benchmark_idempotency():
    """IdempotencyStore 基准测试"""
    from corecore import IdempotencyStore

    store = IdempotencyStore(max_size=10000, ttl_seconds=3600)

    def run():
        for i in range(100):
            key = f"bench-key-{i % 500}"
            result = store.claim(key)
            if result.claimed:
                store.complete(key, result.generation)

    return run


def benchmark_idempotency_batch():
    """IdempotencyStore 批量操作基准测试"""
    from corecore import IdempotencyStore

    store = IdempotencyStore(max_size=50000, ttl_seconds=3600)

    keys = [f"batch-key-{i}" for i in range(1000)]

    def run():
        results = store.claim_batch(keys)
        for key, claimed, gen in results:
            if claimed:
                store.complete(key, gen)

    return run


def benchmark_rate_limiter():
    """RateLimiter 基准测试"""
    from corecore import RateLimiter

    limiter = RateLimiter(max_per_window=1000, window_seconds=60.0)

    def run():
        for i in range(100):
            limiter.check("dingtalk", f"user{i % 50}")

    return run


def benchmark_rate_limiter_batch():
    """RateLimiter 批量检查基准测试"""
    from corecore import RateLimiter

    limiter = RateLimiter(max_per_window=10000, window_seconds=60.0)

    requests = [(f"dingtalk", f"user{i}") for i in range(1000)]

    def run():
        limiter.check_batch(requests)

    return run


def benchmark_token_bucket():
    """TokenBucketRateLimiter 基准测试"""
    from corecore import TokenBucketRateLimiter

    limiter = TokenBucketRateLimiter(rate=1000.0, capacity=10000)

    def run():
        for i in range(100):
            limiter.check("dingtalk", f"user{i % 50}")

    return run


def benchmark_token_bucket_batch():
    """TokenBucketRateLimiter 批量检查基准测试"""
    from corecore import TokenBucketRateLimiter

    limiter = TokenBucketRateLimiter(rate=1000.0, capacity=10000)

    requests = [(f"dingtalk", f"user{i}") for i in range(1000)]

    def run():
        limiter.check_batch(requests)

    return run


async def benchmark_circuit_breaker_async():
    """CircuitBreaker 异步基准测试（需用 asyncio 运行）"""
    from corecore import CircuitBreaker

    cb = CircuitBreaker(
        name="bench",
        failure_threshold=5,
        success_threshold=2,
        recovery_timeout_secs=30.0,
    )

    async def run_async():
        for _ in range(100):
            await cb.record_success()

    return run_async


async def run_circuit_breaker_benchmark():
    """运行 CircuitBreaker 异步基准测试"""
    import asyncio
    import time
    from statistics import mean

    cb = CircuitBreaker(
        name="bench",
        failure_threshold=5,
        success_threshold=2,
        recovery_timeout_secs=30.0,
    )

    iterations = 100
    warmup = 10
    times = []

    # 预热
    for _ in range(warmup):
        await cb.record_success()

    # 实际测量
    for _ in range(iterations):
        start = time.perf_counter()
        await cb.record_success()
        elapsed = (time.perf_counter() - start) * 1000
        times.append(elapsed)

    return {
        "name": "CircuitBreaker 异步操作",
        "iterations": iterations,
        "mean_ms": round(mean(times), 4),
        "min_ms": round(min(times), 4),
        "max_ms": round(max(times), 4),
    }


def run_async_benchmarks():
    """运行所有异步基准测试"""
    import asyncio
    import time
    from statistics import mean, stdev

    print("\n[CircuitBreaker 异步测试]")
    result = asyncio.run(run_circuit_breaker_benchmark())
    print(f"  Mean:          {result['mean_ms']:.4f} ms")
    print(f"  Min:           {result['min_ms']:.4f} ms")
    print(f"  Max:           {result['max_ms']:.4f} ms")
    return result


def benchmark_envelope():
    """Envelope 序列化基准测试"""
    from corecore import Envelope

    env = Envelope(
        id="bench-id",
        type_="dingtalk.message",
        source_kind="dingtalk",
        source_name="bot1",
        msg_kind="text",
        text="这是一条测试消息，包含中文内容用于性能测试",
    )

    def run():
        json_str = env.to_json()
        Envelope.from_json(json_str)

    return run


def run_all_benchmarks():
    """运行所有基准测试"""
    print("\n" + "=" * 60)
    print("Corecore 性能基准测试")
    print("=" * 60)

    results = {}

    # RuleEngine 测试
    print("\n[1/8] RuleEngine 单次匹配...")
    results["rule_engine_single"] = print_benchmark_result(
        benchmark("RuleEngine 单次匹配", benchmark_rule_engine())
    )

    print("\n[2/8] RuleEngine 批量匹配 (1000条)...")
    results["rule_engine_batch"] = print_benchmark_result(
        benchmark("RuleEngine 批量匹配", benchmark_rule_engine_batch(), iterations=100)
    )

    # Idempotency 测试
    print("\n[3/8] IdempotencyStore 操作...")
    results["idempotency_ops"] = print_benchmark_result(
        benchmark("IdempotencyStore 操作", benchmark_idempotency())
    )

    print("\n[4/8] IdempotencyStore 批量 (1000条)...")
    results["idempotency_batch"] = print_benchmark_result(
        benchmark("IdempotencyStore 批量", benchmark_idempotency_batch(), iterations=50)
    )

    # RateLimiter vs TokenBucket 对比测试
    print("\n[5/7] SlidingWindow RateLimiter 检查...")
    results["rate_limiter_check"] = print_benchmark_result(
        benchmark("SlidingWindow RateLimiter 检查", benchmark_rate_limiter())
    )

    print("\n[6/7] TokenBucket RateLimiter 检查...")
    results["token_bucket_check"] = print_benchmark_result(
        benchmark("TokenBucket RateLimiter 检查", benchmark_token_bucket())
    )

    print("\n[7/7] SlidingWindow 批量检查 (1000条)...")
    results["rate_limiter_batch"] = print_benchmark_result(
        benchmark("SlidingWindow 批量检查", benchmark_rate_limiter_batch(), iterations=50)
    )

    print("\n[8/8] TokenBucket 批量检查 (1000条)...")
    results["token_bucket_batch"] = print_benchmark_result(
        benchmark("TokenBucket 批量检查", benchmark_token_bucket_batch(), iterations=50)
    )

    # Envelope 测试
    print("\n[9/9] Envelope 序列化...")
    results["envelope_serialize"] = print_benchmark_result(
        benchmark("Envelope 序列化", benchmark_envelope(), iterations=5000)
    )

    # 总结
    print("\n" + "=" * 60)
    print("基准测试总结")
    print("=" * 60)
    for name, ms in results.items():
        print(f"  {name:35s}: {ms:.4f} ms/iter")

    # TokenBucket vs SlidingWindow 对比
    if "rate_limiter_check" in results and "token_bucket_check" in results:
        sw = results["rate_limiter_check"]
        tb = results["token_bucket_check"]
        ratio = sw / tb if tb > 0 else 0
        print(f"\n  TokenBucket vs SlidingWindow (单次): {ratio:.2f}x {'快' if ratio > 1 else '慢'}")

    return results


if __name__ == "__main__":
    results = run_all_benchmarks()
    # 运行异步基准测试
    async_result = run_async_benchmarks()
    print("\n基准测试完成!")
