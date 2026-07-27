"""
Corecore 持续性能优化循环

自动进行性能优化，直到连续 3 轮无显著进步。
运行: python corecore/benchmarks/optimize_loop.py
"""

import subprocess
import time
import gc
import statistics
import os
import sys
from dataclasses import dataclass
from typing import Callable, Optional, Any


@dataclass
class BenchmarkResult:
    name: str
    mean_ms: float
    stdev_ms: float
    ops_per_sec: float
    improvement_pct: float = 0.0
    speedup: float = 1.0


class BenchmarkRunner:
    """高性能基准测试运行器"""

    def __init__(
        self,
        iterations: int = 30,
        warmup: int = 5,
        min_improvement_pct: float = 1.0,
    ):
        self.iterations = iterations
        self.warmup = warmup
        self.min_improvement_pct = min_improvement_pct

    def measure(self, name: str, func: Callable[[], Any], gc_enabled: bool = False) -> BenchmarkResult:
        """测量函数性能"""
        # 预热
        for _ in range(self.warmup):
            func()

        if not gc_enabled:
            gc.collect()
            gc.disable()

        times = []
        for _ in range(self.iterations):
            start = time.perf_counter()
            func()
            elapsed = (time.perf_counter() - start) * 1000
            times.append(elapsed)

        if not gc_enabled:
            gc.enable()
            gc.collect()

        mean_ms = statistics.mean(times)
        stdev_ms = statistics.stdev(times) if len(times) > 1 else 0
        ops = self.iterations / (sum(times) / 1000) if sum(times) > 0 else 0

        return BenchmarkResult(
            name=name,
            mean_ms=mean_ms,
            stdev_ms=stdev_ms,
            ops_per_sec=ops,
        )

    def compare(self, baseline: BenchmarkResult, current: BenchmarkResult) -> BenchmarkResult:
        """比较两个结果，计算改进"""
        improvement_pct = ((baseline.mean_ms - current.mean_ms) / baseline.mean_ms) * 100
        speedup = baseline.mean_ms / current.mean_ms if current.mean_ms > 0 else 1.0
        return BenchmarkResult(
            name=current.name,
            mean_ms=current.mean_ms,
            stdev_ms=current.stdev_ms,
            ops_per_sec=current.ops_per_sec,
            improvement_pct=improvement_pct,
            speedup=speedup,
        )


def print_header(text: str, width: int = 80):
    """打印标题"""
    print(f"\n{'=' * width}")
    print(f"  {text}")
    print(f"{'=' * width}")


def print_result(result: BenchmarkResult, baseline: Optional[BenchmarkResult] = None, prefix: str = ""):
    """打印结果"""
    if baseline:
        print(f"{prefix}{result.name}: {result.mean_ms:.4f} ms (±{result.stdev_ms:.4f}) "
              f"[改进: {result.improvement_pct:+.2f}% | 加速: {result.speedup:.2f}x | {result.ops_per_sec:,.0f} ops/s]")
    else:
        print(f"{prefix}{result.name}: {result.mean_ms:.4f} ms (±{result.stdev_ms:.4f}) [{result.ops_per_sec:,.0f} ops/s]")


def run_benchmarks() -> dict[str, BenchmarkResult]:
    """运行所有基准测试"""
    from corecore import RuleEngine, IdempotencyStore, SlidingWindowRateLimiter, Envelope

    runner = BenchmarkRunner(iterations=30, warmup=5)
    results = {}

    # RuleEngine 批量匹配
    def bench_rule_engine():
        engine = RuleEngine(cache_capacity=50000)
        engine.add_keyword_rule(["订单", "取消", "查询", "退款"], case_sensitive=False)
        engine.add_keyword_rule(["紧急", "重要", "优先"], case_sensitive=False)
        engine.add_regex_rule(r"order-\d{6,}")
        engine.add_regex_rule(r"refund-\d+")
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        engine.add_msg_kind_rule(["text", "image"])
        texts = [f"测试消息{i}取消订单{i}" for i in range(1000)]
        types = ["dingtalk.message"] * 1000
        engine.match_batch(texts, types)

    results["rule_engine_batch"] = runner.measure("RuleEngine Batch (1000条)", bench_rule_engine)

    # IdempotencyStore 批量
    def bench_idempotency():
        store = IdempotencyStore(max_size=50000, ttl_seconds=3600)
        keys = [f"batch-key-{i}" for i in range(1000)]
        res = store.claim_batch(keys)
        for key, claimed, gen in res:
            if claimed:
                store.complete(key, gen)

    results["idempotency_batch"] = runner.measure("IdempotencyStore Batch (1000条)", bench_idempotency)

    # SlidingWindow RateLimiter 批量
    def bench_rate_limiter():
        limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
        requests = [(f"dingtalk", f"user{i}") for i in range(1000)]
        limiter.check_batch(requests)

    results["rate_limiter_batch"] = runner.measure("SlidingWindow RateLimiter Batch (1000条)", bench_rate_limiter)

    # Envelope 序列化
    def bench_envelope():
        env = Envelope(
            id="bench-id",
            type_="dingtalk.message",
            source_kind="dingtalk",
            source_name="bot1",
            msg_kind="text",
            text="这是一条测试消息，包含中文内容用于性能测试",
        )
        for _ in range(100):
            env.to_json()
            Envelope.from_json(env.to_json())

    results["envelope_serialize"] = runner.measure("Envelope Serialize (100次)", bench_envelope)

    return results


def build_corecore() -> bool:
    """构建 corecore 扩展"""
    print("\n  [Building corecore...]")
    result = subprocess.run(
        ["cargo", "build", "--release"],
        cwd="corecore",
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"  Build failed:\n{result.stderr}")
        return False
    print("  [Build successful]")
    return True


def restart_python_module():
    """重新导入模块以使用新构建的扩展"""
    modules_to_remove = [key for key in sys.modules.keys() if key.startswith('corecore')]
    for mod in modules_to_remove:
        del sys.modules[mod]


# 优化项列表
OPTIMIZATIONS = [
    {
        "name": "envelope_ahash",
        "description": "Envelope: 使用 ahash::AHashMap 替代 HashMap",
        "file": "corecore/src/envelope.rs",
        "changes": [
            ("use std::collections::HashMap;", "use ahash::AHashMap;"),
            ("HashMap<String, String>,", "AHashMap<String, String>,"),
            ("HashMap<String, String>,", "AHashMap<String, String>,"),
            ("HashMap::new()", "AHashMap::default()"),
            ("HashMap::new()", "AHashMap::default()"),
        ],
    },
    {
        "name": "circuit_breaker_ahash",
        "description": "CircuitBreaker: 使用 ahash::AHashMap",
        "file": "corecore/src/circuit_breaker.rs",
        "changes": [
            ("use std::collections::HashMap;", "use ahash::AHashMap;"),
            ("HashMap<String, PyCircuitBreaker>>", "AHashMap<String, PyCircuitBreaker>>"),
            ("HashMap::new()", "AHashMap::default()"),
        ],
    },
    {
        "name": "rate_limiter_tuple_key",
        "description": "SlidingWindow: 使用 tuple 作为 key 避免额外结构体开销",
        "file": "corecore/src/rate_limiter.rs",
        "changes": [
            (
                '''#[derive(Debug, Clone, Hash, Eq, PartialEq)]
struct SourceKey {
    kind: String,
    name: String,
}

impl SourceKey {
    #[inline]
    fn new(kind: &str, name: &str) -> Self {
        Self {
            kind: kind.to_string(),
            name: name.to_string(),
        }
    }
}''',
                '''/// 使用 tuple 作为 key，避免额外的哈希计算
type SourceKey = (String, String);'''
            ),
            ("SourceKey::new(kind, name)", "make_source_key(kind.to_string(), name.to_string())"),
            ("SourceKey { kind, name }", "make_source_key(kind, name)"),
            ("let key = SourceKey { kind, name };", "let key = (kind, name);"),
        ],
    },
    {
        "name": "token_bucket_tuple_key",
        "description": "TokenBucket: 使用 tuple 作为 key",
        "file": "corecore/src/token_bucket.rs",
        "changes": [
            (
                '''#[derive(Debug, Clone, Hash, Eq, PartialEq)]
struct SourceKey {
    kind: String,
    name: String,
}

impl SourceKey {
    #[inline]
    fn new(kind: &str, name: &str) -> Self {
        Self {
            kind: kind.to_string(),
            name: name.to_string(),
        }
    }
}''',
                '''/// 使用 tuple 作为 key
type SourceKey = (String, String);'''
            ),
        ],
    },
]


def apply_changes(file_path: str, changes: list) -> bool:
    """应用一组更改到文件"""
    if not os.path.exists(file_path):
        return False

    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()

    original = content
    for old, new in changes:
        content = content.replace(old, new)

    if content == original:
        return False

    with open(file_path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def revert_file(file_path: str, backup: str):
    """恢复文件"""
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(backup)


def run_optimization_round(runner: BenchmarkRunner, baseline: dict, optimizations: list, applied: list, failed: list) -> tuple[Optional[dict], Optional[dict], float]:
    """运行一轮优化尝试"""
    best_opt = None
    best_result = None
    best_improvement = 0.0

    for i, opt in enumerate(optimizations):
        if opt["name"] in applied or opt["name"] in failed:
            continue

        file_path = opt["file"]
        if not os.path.exists(file_path):
            failed.append(opt["name"])
            continue

        print(f"\n  [{i+1}/{len(optimizations)}] {opt['name']}")
        print(f"  描述: {opt['description']}")

        # 备份
        with open(file_path, "r", encoding="utf-8") as f:
            backup = f.read()

        # 应用
        if not apply_changes(file_path, opt["changes"]):
            print(f"  -> 跳过（无需更改）")
            failed.append(opt["name"])
            continue

        # 构建
        if not build_corecore():
            print(f"  -> 跳过（构建失败）")
            revert_file(file_path, backup)
            failed.append(opt["name"])
            continue

        # 重新导入
        restart_python_module()

        # 测量
        try:
            current = run_benchmarks()
        except Exception as e:
            print(f"  -> 跳过（运行失败: {e}）")
            revert_file(file_path, backup)
            failed.append(opt["name"])
            continue

        # 计算总体改进
        total_improvement = 0.0
        for name in baseline:
            if name in current:
                imp = ((baseline[name].mean_ms - current[name].mean_ms) / baseline[name].mean_ms) * 100
                total_improvement += imp

        avg_improvement = total_improvement / len(baseline)
        print(f"\n  结果: 平均改进 {avg_improvement:+.2f}%")

        # 详细结果
        for name in baseline:
            if name in current:
                imp = ((baseline[name].mean_ms - current[name].mean_ms) / baseline[name].mean_ms) * 100
                marker = ""
                if imp > 1:
                    marker = " [改进]"
                elif imp < -1:
                    marker = " [退化]"
                print(f"    {name}: {baseline[name].mean_ms:.4f} -> {current[name].mean_ms:.4f} ms ({imp:+.2f}%){marker}")

        if avg_improvement > best_improvement:
            best_improvement = avg_improvement
            best_opt = opt
            best_result = current

    return best_opt, best_result, best_improvement


def run_optimization_loop():
    """运行优化循环"""
    print_header("Corecore 持续性能优化循环")
    print("策略: 持续优化直到连续 3 轮无显著进步")
    print("注意: 需要编译 Rust 代码，每次优化后会自动构建")

    runner = BenchmarkRunner(iterations=30, warmup=5, min_improvement_pct=1.0)

    # 建立基线
    print_header("建立基线 (Round 0)")
    baseline = run_benchmarks()
    for name, result in baseline.items():
        print_result(result, prefix="  ")

    total_improvement = 0.0
    best_results = baseline.copy()
    applied = []
    failed = []
    no_improve_rounds = 0
    round_num = 1

    while no_improve_rounds < 3 and round_num <= 20:
        print_header(f"优化轮次 {round_num}")

        best_opt, best_result, best_improvement = run_optimization_round(
            runner, baseline, OPTIMIZATIONS, applied, failed
        )

        if best_opt and best_improvement >= runner.min_improvement_pct:
            print(f"\n  >>> 本轮最佳: {best_opt['name']} (+{best_improvement:.2f}%)")
            applied.append(best_opt["name"])
            best_results = best_result

            # 更新基线
            for name in baseline:
                if name in best_results:
                    baseline[name] = best_results[name]

            total_improvement += best_improvement
            no_improve_rounds = 0
        else:
            no_improve_rounds += 1
            print(f"\n  >>> 本轮无显著改进 ({no_improve_rounds}/3)")

        round_num += 1

    # 最终总结
    print_header("优化总结")
    print(f"  总轮次: {round_num - 1}")
    print(f"  应用优化: {len(applied)}")
    print(f"  失败/跳过: {len(failed)}")
    print(f"  总改进: {total_improvement:+.2f}%")

    if applied:
        print(f"\n  已应用的优化:")
        for name in applied:
            print(f"    - {name}")

    print(f"\n  最终结果对比:")
    for name, result in best_results.items():
        orig = baseline[name]
        r = runner.compare(orig, result)
        print(f"    {name}: {orig.mean_ms:.4f} ms -> {result.mean_ms:.4f} ms ({r.improvement_pct:+.2f}%)")


if __name__ == "__main__":
    run_optimization_loop()
