"""
Corecore 自动化性能优化迭代器

按照优化优先级系统性地尝试各种优化策略，
直到连续 N 次优化无显著进步后停止。
"""

import gc
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any


class OptimizationCategory(Enum):
    """优化类别"""
    MEMORY = auto()      # 内存分配优化
    ALGORITHM = auto()   # 算法优化
    CACHE = auto()       # 缓存优化
    FFI = auto()         # FFI 边界优化
    CONCURRENCY = auto()  # 并发优化


@dataclass
class OptimizationAttempt:
    """一次优化尝试"""
    name: str
    category: OptimizationCategory
    description: str
    apply: Callable[[], Any]  # 应用优化的函数，返回 (优化后函数, 改进百分比)
    enabled: bool = True


@dataclass
class OptimizationSession:
    """优化会话状态"""
    baseline_ms: float
    current_ms: float
    round_num: int
    no_improve_count: int
    total_improvement_pct: float
    applied_optimizations: list[str] = field(default_factory=list)


class AutoOptimizer:
    """
    自动化性能优化器

    持续尝试不同的优化策略，直到:
    1. 连续 N 次优化无显著进步
    2. 达到最大迭代次数
    """

    def __init__(
        self,
        name: str,
        baseline_func: Callable[[], Any],
        iterations: int = 1000,
        warmup: int = 100,
        max_no_improve: int = 3,
        min_improvement_pct: float = 1.0,
        max_rounds: int = 20,
    ):
        self.name = name
        self.baseline_func = baseline_func
        self.iterations = iterations
        self.warmup = warmup
        self.max_no_improve = max_no_improve
        self.min_improvement_pct = min_improvement_pct
        self.max_rounds = max_rounds

        self.session = None
        self.results: list[dict] = []

    def _measure(self, func: Callable[[], Any], label: str = "") -> dict:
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
            elapsed = (time.perf_counter() - start) * 1000  # ms
            times.append(elapsed)

        gc.enable()
        gc.collect()

        mean_ms = statistics.mean(times)
        median_ms = statistics.median(times)
        min_ms = min(times)
        max_ms = max(times)
        stdev_ms = statistics.stdev(times) if len(times) > 1 else 0
        ops_per_sec = self.iterations / (sum(times) / 1000) if sum(times) > 0 else 0

        return {
            "label": label,
            "iterations": self.iterations,
            "mean_ms": mean_ms,
            "median_ms": median_ms,
            "min_ms": min_ms,
            "max_ms": max_ms,
            "stdev_ms": stdev_ms,
            "ops_per_sec": ops_per_sec,
        }

    def _print_result(self, result: dict, prefix: str = ""):
        """打印测量结果"""
        print(f"{prefix}{'─' * 60}")
        print(f"{prefix}{result['label']}")
        print(f"{prefix}{'─' * 60}")
        print(f"{prefix}  Mean:       {result['mean_ms']:.4f} ms")
        print(f"{prefix}  Median:     {result['median_ms']:.4f} ms")
        print(f"{prefix}  Min:        {result['min_ms']:.4f} ms")
        print(f"{prefix}  Max:        {result['max_ms']:.4f} ms")
        print(f"{prefix}  StdDev:     {result['stdev_ms']:.4f} ms")
        print(f"{prefix}  Ops/sec:    {result['ops_per_sec']:,.0f}")

    def run_optimization_round(
        self,
        baseline_func: Callable[[], Any],
        optimizations: list[tuple[str, Callable[[], Callable[[], Any]], str]],
    ) -> tuple[bool, dict | None, str | None]:
        """
        运行一轮优化尝试

        返回: (是否有改进, 改进后的测量结果, 优化的名称)
        """
        # 测量 baseline
        baseline_result = self._measure(baseline_func, f"{self.name} (baseline)")
        self._print_result(baseline_result, "  ")

        best_improvement = 0.0
        best_result = None
        best_optimization_name = None

        for opt_name, opt_func, opt_desc in optimizations:
            print(f"\n  {'─' * 50}")
            print(f"  Trying: {opt_name}")
            print(f"  {opt_desc}")

            try:
                optimized_func = opt_func()
                result = self._measure(optimized_func, f"{self.name} ({opt_name})")
                self._print_result(result, "    ")

                baseline_mean = baseline_result['mean_ms']
                result_mean = result['mean_ms']
                improvement_pct = ((baseline_mean - result_mean) / baseline_mean) * 100
                speedup = baseline_mean / result_mean if result_mean > 0 else 1.0

                print(f"    Improvement: {improvement_pct:+.2f}% (speedup: {speedup:.2f}x)")

                if improvement_pct > best_improvement:
                    best_improvement = improvement_pct
                    best_result = result
                    best_optimization_name = opt_name

            except Exception as e:
                print(f"    Error: {e}")

        if best_improvement >= self.min_improvement_pct:
            return True, best_result, best_optimization_name
        return False, best_result, best_optimization_name

    def run(
        self,
        optimization_strategies: dict[str, list[tuple[str, Callable[[], Callable[[], Any]], str]]],
    ) -> dict:
        """
        运行完整的优化循环

        optimization_strategies: dict[str, list[tuple[str, Callable, str]]]
        """
        print(f"\n{'=' * 70}")
        print("Corecore Automated Optimization Loop")
        print(f"{'=' * 70}")
        print(f"Target: {self.name}")
        print("Parameters:")
        print(f"  Iterations:     {self.iterations}")
        print(f"  Warmup:        {self.warmup}")
        print(f"  Min improvement: {self.min_improvement_pct}%")
        print(f"  Max no-improve: {self.max_no_improve}")
        print(f"  Max rounds:    {self.max_rounds}")

        all_results = []
        no_improve_count = 0
        total_improvement = 0.0
        current_baseline_func = self.baseline_func

        for round_num in range(1, self.max_rounds + 1):
            if no_improve_count >= self.max_no_improve:
                print(f"\n{'=' * 70}")
                print(f"STOPPED: {no_improve_count} consecutive rounds "
                  f"without significant improvement")
                break

            print(f"\n{'=' * 70}")
            print(f"OPTIMIZATION ROUND {round_num}/{self.max_rounds}")
            print(f"{'=' * 70}")

            round_results = {}

            for module_name, strategies in optimization_strategies.items():
                print(f"\n--- Module: {module_name} ---")

                has_improvement, result, opt_name = self.run_optimization_round(
                    current_baseline_func,
                    strategies
                )

                if has_improvement and result:
                    baseline_measure = self._measure(current_baseline_func, "baseline")
                    baseline_mean = baseline_measure['mean_ms']
                    result_mean = result['mean_ms']
                    round_results[module_name] = {
                        "optimization": opt_name,
                        "result": result,
                        "improvement": ((baseline_mean - result_mean) / baseline_mean * 100),
                    }
                elif result:
                    round_results[module_name] = {
                        "optimization": None,
                        "result": result,
                        "improvement": 0
                    }

            # 检查是否有显著改进
            round_has_improvement = any(
                r.get("improvement", 0) >= self.min_improvement_pct
                for r in round_results.values()
            )

            if round_has_improvement:
                total_round_improvement = max(
                    r.get("improvement", 0)
                    for r in round_results.values()
                )
                total_improvement += total_round_improvement
                no_improve_count = 0
                print(
                    f"\n>>> Round {round_num}: Significant improvement found! "
                    f"Total: {total_improvement:.2f}%"
                )
            else:
                no_improve_count += 1
                print(
                    f"\n>>> Round {round_num}: No significant improvement "
                    f"({no_improve_count}/{self.max_no_improve})"
                )

            all_results.append({
                "round": round_num,
                "results": round_results,
                "total_improvement": total_improvement,
                "no_improve_count": no_improve_count,
            })

        # 打印总结
        self._print_summary(all_results, total_improvement)

        return {
            "total_rounds": len(all_results),
            "total_improvement": total_improvement,
            "final_no_improve_count": no_improve_count,
            "results": all_results,
        }

    def _print_summary(self, results: list[dict], total_improvement: float):
        """打印优化总结"""
        print(f"\n{'=' * 70}")
        print("OPTIMIZATION SUMMARY")
        print(f"{'=' * 70}")
        print(f"  Total rounds:      {len(results)}")
        print(f"  Total improvement: {total_improvement:+.2f}%")

        if results:
            best_round = max(results, key=lambda x: x["total_improvement"])
            print(f"  Best round:        {best_round['round']}")

        print("  Stopped because:   ", end="")
        if len(results) >= self.max_rounds:
            print(f"Reached max rounds ({self.max_rounds})")
        elif results and results[-1]["no_improve_count"] >= self.max_no_improve:
            print(f"{self.max_no_improve} consecutive rounds without improvement")
        else:
            print("Completed all rounds")


def create_baseline_benchmarks():
    """创建基线基准测试函数"""
    from corecore import Envelope, IdempotencyStore, RuleEngine, SlidingWindowRateLimiter

    def bench_rule_engine():
        engine = RuleEngine(cache_capacity=10000)
        engine.add_keyword_rule(["订单", "取消", "查询", "退款"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_type_rule("dingtalk.*")
        engine.add_msg_kind_rule(["text", "image"])

        texts = [f"测试消息{i}取消订单{i}" for i in range(1000)]
        types = ["dingtalk.message"] * 1000
        engine.match_batch(texts, types)

    def bench_idempotency():
        store = IdempotencyStore(max_size=10000, ttl_seconds=3600)
        keys = [f"bench-key-{i}" for i in range(1000)]
        store.claim_batch(keys)

    def bench_rate_limiter():
        limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
        requests = [("dingtalk", f"user{i}") for i in range(1000)]
        limiter.check_batch(requests)

    def bench_envelope():
        env = Envelope(
            id="bench-id",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot1",
            msg_kind="text",
            text="这是一条测试消息",
        )
        for _ in range(100):
            env.to_json()
            Envelope.from_json(env.to_json())

    return {
        "rule_engine": bench_rule_engine,
        "idempotency": bench_idempotency,
        "rate_limiter": bench_rate_limiter,
        "envelope": bench_envelope,
    }
