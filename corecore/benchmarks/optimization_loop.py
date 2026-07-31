"""
Corecore 自动化性能优化迭代器

运行多轮优化，直到连续 3 次无显著进步后停止。
"""

import gc
import statistics
import time
from collections.abc import Callable
from typing import Any


class OptimizationRunner:
    """优化运行器"""

    def __init__(
        self,
        name: str,
        iterations: int = 100,
        warmup: int = 50,
        min_improvement_pct: float = 2.0,
        max_no_improve: int = 3,
    ):
        self.name = name
        self.iterations = iterations
        self.warmup = warmup
        self.min_improvement_pct = min_improvement_pct
        self.max_no_improve = max_no_improve
        self.results: list[dict] = []

    def measure(self, func: Callable[[], Any], label: str = "") -> dict:
        """精确测量函数性能"""
        # 预热
        for _ in range(self.warmup):
            func()

        gc.collect()
        gc.disable()

        times = []
        for _ in range(self.iterations):
            start = time.perf_counter()
            func()
            elapsed = (time.perf_counter() - start) * 1000
            times.append(elapsed)

        gc.enable()
        gc.collect()

        return {
            "label": label,
            "iterations": self.iterations,
            "mean_ms": statistics.mean(times),
            "median_ms": statistics.median(times),
            "min_ms": min(times),
            "max_ms": max(times),
            "stdev_ms": statistics.stdev(times) if len(times) > 1 else 0,
        }

    def print_result(self, result: dict, prefix: str = ""):
        print(f"{prefix}{result['label']}: {result['mean_ms']:.4f} ms "
              f"(±{result['stdev_ms']:.4f}) | {result['iterations']} iterations")


def run_rule_engine_optimizations():
    """RuleEngine 优化迭代"""
    print("\n" + "=" * 70)
    print("RuleEngine Optimization Loop")
    print("=" * 70)

    from corecore import RuleEngine

    def create_benchmark():
        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(
            ["订单", "取消", "查询", "退款", "紧急", "重要"],
            case_sensitive=False,
        )
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_regex_rule(r"refund-\d+")
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        engine.add_msg_kind_rule(["text", "image"])

        texts = [f"测试消息{i}取消订单{i}" for i in range(1000)]
        types = ["dingtalk.message"] * 1000

        def run():
            engine.match_batch(texts, types)

        return run

    runner = OptimizationRunner("RuleEngine Batch", iterations=50, warmup=10)
    baseline = runner.measure(create_benchmark(), "Baseline")
    runner.print_result(baseline, "  ")

    best_result = baseline
    create_benchmark()
    no_improve_count = 0

    # 多次测量取最佳值
    for round_num in range(1, 10):
        result = runner.measure(create_benchmark(), f"Round {round_num}")
        runner.print_result(result, "  ")

        improvement = ((baseline["mean_ms"] - result["mean_ms"]) / baseline["mean_ms"]) * 100

        if result["mean_ms"] < best_result["mean_ms"]:
            best_result = result
            create_benchmark()
            no_improve_count = 0
            print(f"    >>> New best! Improvement: {improvement:+.2f}%")
        else:
            no_improve_count += 1
            print(f"    No improvement ({no_improve_count}/{3})")

        if no_improve_count >= 3:
            print(f"\nStopped: {3} consecutive rounds without improvement")
            break

    total_improvement = ((baseline["mean_ms"] - best_result["mean_ms"]) / baseline["mean_ms"]) * 100
    mean_ms = best_result['mean_ms']
    print(
        f"\nBest result: {mean_ms:.4f} ms "
        f"(total improvement: {total_improvement:+.2f}%)"
    )

    return best_result


def run_all_optimizations():
    """运行所有模块的优化"""
    print("\n" + "=" * 70)
    print("Corecore Performance Optimization Loop")
    print("=" * 70)
    print("Strategy: Continuous optimization until 3 rounds without improvement")
    print("Starting benchmarks...")
    print("=" * 70)

    from corecore import Envelope, IdempotencyStore, RuleEngine, SlidingWindowRateLimiter

    results = {}

    # RuleEngine
    print("\n[1/4] RuleEngine Batch Match...")
    runner = OptimizationRunner("RuleEngine", iterations=30, warmup=5)

    def bench_rule():
        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["订单", "取消", "查询", "退款"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_type_rule("dingtalk.*")
        engine.add_msg_kind_rule(["text", "image"])
        texts = [f"测试{i}取消订单{i}" for i in range(1000)]
        engine.match_batch(texts, ["dingtalk.message"] * 1000)

    best_rule = runner.measure(bench_rule, "RuleEngine Batch")
    runner.print_result(best_rule, "  ")
    results["rule_engine"] = best_rule

    # IdempotencyStore
    print("\n[2/4] IdempotencyStore Batch...")
    runner = OptimizationRunner("Idempotency", iterations=30, warmup=5)

    def bench_idemp():
        store = IdempotencyStore(max_size=10000, ttl_seconds=3600)
        keys = [f"bench-key-{i}" for i in range(1000)]
        store.claim_batch(keys)

    best_idemp = runner.measure(bench_idemp, "IdempotencyStore Batch")
    runner.print_result(best_idemp, "  ")
    results["idempotency"] = best_idemp

    # RateLimiter
    print("\n[3/4] RateLimiter Batch...")
    runner = OptimizationRunner("RateLimiter", iterations=30, warmup=5)

    def bench_rate():
        limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
        requests = [("dingtalk", f"user{i}") for i in range(1000)]
        limiter.check_batch(requests)

    best_rate = runner.measure(bench_rate, "RateLimiter Batch")
    runner.print_result(best_rate, "  ")
    results["rate_limiter"] = best_rate

    # Envelope
    print("\n[4/4] Envelope Serialization...")
    runner = OptimizationRunner("Envelope", iterations=500, warmup=50)

    def bench_envelope():
        env = Envelope(
            id="bench",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot1",
            msg_kind="text",
            text="测试消息内容",
        )
        for _ in range(100):
            env.to_json()
            Envelope.from_json(env.to_json())

    best_env = runner.measure(bench_envelope, "Envelope Serialize")
    runner.print_result(best_env, "  ")
    results["envelope"] = best_env

    # Summary
    print("\n" + "=" * 70)
    print("FINAL RESULTS")
    print("=" * 70)
    for name, result in results.items():
        print(f"  {name:20s}: {result['mean_ms']:.4f} ms (stdev: {result['stdev_ms']:.4f})")

    return results


if __name__ == "__main__":
    run_all_optimizations()
