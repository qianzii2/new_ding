"""
Corecore 性能优化基准测试框架

提供精确的性能测量、统计分析、内存分析和优化验证。
运行: python -m pytest corecore/benchmarks/benchmark.py -v
"""

import gc
import statistics
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class BenchmarkResult:
    """单次基准测试结果"""
    name: str
    iterations: int
    warmup_iterations: int
    mean_ms: float
    min_ms: float
    max_ms: float
    median_ms: float
    stdev_ms: float
    p95_ms: float
    p99_ms: float
    ops_per_sec: float
    memory_peak_mb: float
    memory_alloc_mb: float


@dataclass
class OptimizationResult:
    """优化效果对比"""
    name: str
    before: BenchmarkResult
    after: BenchmarkResult
    improvement_pct: float
    speedup: float
    memory_reduction_pct: float
    is_significant: bool


@dataclass
class OptimizationRound:
    """单轮优化结果"""
    round_num: int
    baseline: BenchmarkResult | None
    results: list[OptimizationResult]
    improvements_found: list[str]
    total_improvement_pct: float


class ProfilerBenchmark:
    """带内存分析的基准测试"""

    def __init__(
        self,
        name: str,
        func: Callable[[], Any],
        iterations: int = 1000,
        warmup: int = 100,
        profile_memory: bool = True,
    ):
        self.name = name
        self.func = func
        self.iterations = iterations
        self.warmup = warmup
        self.profile_memory = profile_memory

    def run(self) -> BenchmarkResult:
        """运行基准测试并返回结果"""
        # 预热
        for _ in range(self.warmup):
            self.func()

        gc.collect()
        if self.profile_memory:
            tracemalloc.start()

        times = []
        for _ in range(self.iterations):
            gc.disable()
            start = time.perf_counter()
            self.func()
            elapsed = (time.perf_counter() - start) * 1000  # ms
            times.append(elapsed)
            gc.enable()

        memory_peak = 0.0
        memory_alloc = 0.0
        if self.profile_memory:
            current, peak = tracemalloc.get_traced_memory()
            memory_peak = peak / (1024 * 1024)
            memory_alloc = current / (1024 * 1024)
            tracemalloc.stop()

        times_sorted = sorted(times)
        p95_idx = int(len(times_sorted) * 0.95)
        p99_idx = int(len(times_sorted) * 0.99)

        total_time_ms = sum(times)
        ops_per_sec = self.iterations / (total_time_ms / 1000) if total_time_ms > 0 else 0

        return BenchmarkResult(
            name=self.name,
            iterations=self.iterations,
            warmup_iterations=self.warmup,
            mean_ms=round(statistics.mean(times), 4),
            min_ms=round(min(times), 4),
            max_ms=round(max(times), 4),
            median_ms=round(statistics.median(times), 4),
            stdev_ms=round(statistics.stdev(times) if len(times) > 1 else 0, 4),
            p95_ms=round(times_sorted[p95_idx] if p95_idx < len(times_sorted) else times[-1], 4),
            p99_ms=round(times_sorted[p99_idx] if p99_idx < len(times_sorted) else times[-1], 4),
            ops_per_sec=round(ops_per_sec),
            memory_peak_mb=round(memory_peak, 3),
            memory_alloc_mb=round(memory_alloc, 3),
        )

    def compare(self, other: "ProfilerBenchmark") -> OptimizationResult:
        """比较两次基准测试"""
        before = self.run()
        after = other.run()
        return self._compute_comparison(before, after)

    def _compute_comparison(
        self, before: BenchmarkResult, after: BenchmarkResult
    ) -> OptimizationResult:
        before_mean = before.mean_ms
        after_mean = after.mean_ms
        improvement_pct = ((before_mean - after_mean) / before_mean) * 100 if before_mean > 0 else 0
        speedup = before_mean / after_mean if after_mean > 0 else 1.0
        before_mem = before.memory_peak_mb
        after_mem = after.memory_peak_mb
        memory_reduction = ((before_mem - after_mem) / before_mem) * 100 if before_mem > 0 else 0

        # 统计显著性检验 (t-test 简化版)
        is_significant = abs(improvement_pct) > 2.0

        return OptimizationResult(
            name=before.name,
            before=before,
            after=after,
            improvement_pct=round(improvement_pct, 2),
            speedup=round(speedup, 2),
            memory_reduction_pct=round(memory_reduction, 2),
            is_significant=is_significant,
        )


def print_benchmark_result(result: BenchmarkResult, prefix: str = ""):
    """格式化打印基准结果"""
    print(f"\n{prefix}{'=' * 60}")
    print(f"{prefix}Benchmark: {result.name}")
    print(f"{prefix}{'=' * 60}")
    print(f"{prefix}  Iterations:        {result.iterations:,}")
    print(f"{prefix}  Warmup:            {result.warmup_iterations:,}")
    print(f"{prefix}  Mean:              {result.mean_ms:.4f} ms")
    print(f"{prefix}  Median:            {result.median_ms:.4f} ms")
    print(f"{prefix}  Min:               {result.min_ms:.4f} ms")
    print(f"{prefix}  Max:               {result.max_ms:.4f} ms")
    print(f"{prefix}  StdDev:            {result.stdev_ms:.4f} ms")
    print(f"{prefix}  P95:               {result.p95_ms:.4f} ms")
    print(f"{prefix}  P99:               {result.p99_ms:.4f} ms")
    print(f"{prefix}  Ops/sec:           {result.ops_per_sec:,.0f}")
    if result.memory_peak_mb > 0:
        print(f"{prefix}  Memory Peak:       {result.memory_peak_mb:.3f} MB")
        print(f"{prefix}  Memory Alloc:      {result.memory_alloc_mb:.3f} MB")
    return result


def print_optimization_result(result: OptimizationResult, prefix: str = ""):
    """格式化打印优化结果"""
    print(f"\n{prefix}{'=' * 60}")
    print(f"{prefix}Optimization: {result.name}")
    print(f"{prefix}{'=' * 60}")
    print(
        f"{prefix}  Before: {result.before.mean_ms:.4f} ms "
        f"({result.before.ops_per_sec:,.0f} ops/s)"
    )
    print(
        f"{prefix}  After:  {result.after.mean_ms:.4f} ms "
        f"({result.after.ops_per_sec:,.0f} ops/s)"
    )
    print(f"{prefix}  Speedup:       {result.speedup:.2f}x")
    print(f"{prefix}  Improvement:    {result.improvement_pct:+.2f}%")
    if result.memory_reduction_pct != 0:
        print(f"{prefix}  Memory Reduce:    {result.memory_reduction_pct:+.2f}%")
    print(f"{prefix}  Significant:     {'✓' if result.is_significant else '✗'}")


# ============ 优化迭代器 ============

class OptimizationLoop:
    """
    自动化优化循环

    持续运行优化直到:
    1. 连续 N 次优化无显著进步
    2. 达到最大迭代次数
    3. 发生错误
    """

    def __init__(
        self,
        name: str,
        baseline_func: Callable[[], BenchmarkResult],
        optimize_func: Callable[[int], tuple[Callable[[], Any], str]],
        max_no_improve: int = 3,
        min_improvement_pct: float = 1.0,
        max_rounds: int = 20,
    ):
        self.name = name
        self.baseline_func = baseline_func
        self.optimize_func = optimize_func
        self.max_no_improve = max_no_improve
        self.min_improvement_pct = min_improvement_pct
        self.max_rounds = max_rounds
        self.rounds: list[OptimizationRound] = []
        self.best_result: BenchmarkResult | None = None
        self.best_round: int = 0

    def run(self) -> OptimizationRound:
        """运行完整的优化循环"""
        print(f"\n{'=' * 70}")
        print(f"Starting Optimization Loop: {self.name}")
        print(f"{'=' * 70}")
        print(f"Max no-improve rounds: {self.max_no_improve}")
        print(f"Min improvement threshold: {self.min_improvement_pct}%")
        print(f"Max rounds: {self.max_rounds}")

        baseline = self.baseline_func()
        print_benchmark_result(baseline, "  ")
        self.best_result = baseline

        no_improve_count = 0
        round_num = 1

        while round_num <= self.max_rounds and no_improve_count < self.max_no_improve:
            print(f"\n{'─' * 70}")
            print(f"Round {round_num}...")
            print(f"{'─' * 70}")

            optimize_fn, description = self.optimize_func(round_num)
            print(f"  Optimization: {description}")

            # 运行优化后的基准测试
            optimized_bench = ProfilerBenchmark(
                name=f"{self.name} (optimized round {round_num})",
                func=optimize_fn,
                iterations=baseline.iterations,
                warmup=baseline.warmup_iterations,
            )
            optimized_result = optimized_bench.run()
            print_benchmark_result(optimized_result, "  ")

            # 计算改进
            baseline_mean = baseline.mean_ms
            optimized_mean = optimized_result.mean_ms
            improvement_pct = ((baseline_mean - optimized_mean) / baseline_mean) * 100
            speedup = baseline_mean / optimized_mean if optimized_mean > 0 else 1.0

            opt_result = OptimizationResult(
                name=description,
                before=baseline,
                after=optimized_result,
                improvement_pct=improvement_pct,
                speedup=speedup,
                memory_reduction_pct=0,
                is_significant=improvement_pct >= self.min_improvement_pct,
            )
            print_optimization_result(opt_result, "  ")

            round_record = OptimizationRound(
                round_num=round_num,
                baseline=baseline,
                results=[opt_result],
                improvements_found=[description] if opt_result.is_significant else [],
                total_improvement_pct=improvement_pct,
            )
            self.rounds.append(round_record)

            if opt_result.is_significant:
                no_improve_count = 0
                if optimized_result.mean_ms < self.best_result.mean_ms:
                    self.best_result = optimized_result
                    self.best_round = round_num
                    print(f"\n  *** New best result! Round {round_num} ***")
                baseline = optimized_result
            else:
                no_improve_count += 1
                print(f"\n  No significant improvement ({no_improve_count}/{self.max_no_improve})")

            round_num += 1

        # 打印总结
        self._print_summary()
        if self.rounds:
            return self.rounds[-1]
        return OptimizationRound(
            round_num=0,
            baseline=baseline,
            results=[],
            improvements_found=[],
            total_improvement_pct=0,
        )

    def _print_summary(self):
        """打印优化总结"""
        print(f"\n{'=' * 70}")
        print(f"Optimization Loop Summary: {self.name}")
        print(f"{'=' * 70}")
        print(f"  Total rounds:          {len(self.rounds)}")
        print(f"  Best round:             {self.best_round}")
        if self.best_result:
            print(f"  Best mean:              {self.best_result.mean_ms:.4f} ms")
        else:
            print("  N/A")
        if self.best_result:
            baseline_mean = self.rounds[0].baseline.mean_ms
            best_mean = self.best_result.mean_ms
            total_improvement = ((baseline_mean - best_mean) / baseline_mean) * 100
            print(f"  Total improvement:      {total_improvement:+.2f}%")

        if len(self.rounds) >= self.max_no_improve:
            recent = self.rounds[-self.max_no_improve:]
            if not any(r.total_improvement_pct >= self.min_improvement_pct for r in recent):
                print(
                    f"\n  Stopped: {self.max_no_improve} consecutive rounds "
                    f"without significant improvement"
                )
