"""
Corecore 自动性能优化循环

持续运行优化迭代，直到连续 3 次优化无进步才停止。
每个迭代包含：基准测试 -> 分析 -> 应用优化 -> 验证 -> 重新编译

运行: python -m corecore.benchmarks.auto_optimize
"""

from __future__ import annotations

import gc
import json
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import msgspec

# ============================================================================
# 配置
# ============================================================================

PROJECT_ROOT = Path(__file__).parent.parent.parent
CORECORE_DIR = PROJECT_ROOT / "corecore"
SRC_DIR = CORECORE_DIR / "src"
CARGO_TOML = CORECORE_DIR / "Cargo.toml"
LIB_RS = SRC_DIR / "lib.rs"

# 基准测试参数
BENCHMARK_ITERATIONS = 5
IMPROVEMENT_THRESHOLD = 0.01  # 1% 改善才算有效
CONSECUTIVE_FAILURES_LIMIT = 3  # 连续 3 次无改善则停止

# 基准测试数据规模
SMALL_BATCH = 100
MEDIUM_BATCH = 1000
LARGE_BATCH = 5000


# ============================================================================
# 数据结构
# ============================================================================

@dataclass
class BenchmarkResult:
    """单次基准测试结果"""
    name: str
    mean_ns: float
    median_ns: float
    std_ns: float
    min_ns: float
    max_ns: float
    ops_per_sec: float


@dataclass
class OptimizationResult:
    """优化迭代结果"""
    iteration: int
    timestamp: str
    duration_seconds: float
    baseline: dict[str, BenchmarkResult]
    after: dict[str, BenchmarkResult] | None = None
    improvements: dict[str, float] = field(default_factory=dict)
    code_changes: list[str] = field(default_factory=list)
    test_passed: bool = True
    error: str | None = None


# ============================================================================
# 基准测试框架
# ============================================================================

def run_corecore_benchmark() -> dict[str, BenchmarkResult]:
    """运行 corecore 基准测试，返回各模块性能数据"""
    from corecore import (
        RuleEngine, IdempotencyStore, SlidingWindowRateLimiter, Envelope
    )

    results = {}

    # --- RuleEngine 基准测试 ---
    engine = RuleEngine(cache_capacity=10000)
    engine.add_keyword_rule(["订单", "取消", "查询", "价格", "优惠"], case_sensitive=False)
    engine.add_regex_rule(r"order-\d{6,}")
    engine.add_regex_rule(r"order-\d{10,}")
    engine.add_type_rule("dingtalk.*")
    engine.add_type_rule("erp.**")
    engine.add_msg_kind_rule(["text", "image"])

    texts = [f"我要取消订单order-{i:06d}" for i in range(MEDIUM_BATCH)]
    types = ["dingtalk.message"] * MEDIUM_BATCH
    msg_kinds = [["text"]] * MEDIUM_BATCH

    results["rule_engine_match"] = _bench_func(
        "RuleEngine.match_batch",
        lambda: engine.match_batch(texts, types, msg_kinds),
        iterations=BENCHMARK_ITERATIONS
    )

    # 缓存命中测试
    warmup_texts = texts[:10]
    warmup_types = types[:10]
    engine.match_batch(warmup_texts, warmup_types, msg_kinds[:10])

    results["rule_engine_cache_hit"] = _bench_func(
        "RuleEngine.match_batch (cached)",
        lambda: engine.match_batch(texts, types, msg_kinds),
        iterations=BENCHMARK_ITERATIONS
    )

    # --- IdempotencyStore 基准测试 ---
    store = IdempotencyStore(max_size=100000, ttl_seconds=3600)
    keys = [f"bench_key_{i}" for i in range(MEDIUM_BATCH)]

    results["idempotency_claim_batch"] = _bench_func(
        "IdempotencyStore.claim_batch",
        lambda: store.claim_batch(keys),
        iterations=BENCHMARK_ITERATIONS
    )

    # 完成批量测试
    claim_results = store.claim_batch([f"complete_key_{i}" for i in range(MEDIUM_BATCH)])
    pairs = [(key, gen) for key, claimed, gen in claim_results if claimed]

    results["idempotency_complete_batch"] = _bench_func(
        "IdempotencyStore.complete_batch",
        lambda: store.complete_batch(pairs),
        iterations=BENCHMARK_ITERATIONS
    )

    # --- RateLimiter 基准测试 ---
    limiter = SlidingWindowRateLimiter(max_per_window=10000, window_seconds=60.0)
    requests = [("dingtalk", f"user{i % 1000}") for i in range(MEDIUM_BATCH)]

    results["rate_limiter_check_batch"] = _bench_func(
        "SlidingWindowRateLimiter.check_batch",
        lambda: limiter.check_batch(requests),
        iterations=BENCHMARK_ITERATIONS
    )

    # --- Envelope 基准测试 ---
    env = Envelope(
        id="test_id",
        type_="dingtalk.message",
        source_kind="dingtalk",
        source_name="bot",
        msg_kind="text",
        text="测试消息内容" * 10,
    )

    results["envelope_to_json"] = _bench_func(
        "Envelope.to_json",
        lambda: env.to_json(),
        iterations=BENCHMARK_ITERATIONS
    )

    json_str = env.to_json()
    results["envelope_from_json"] = _bench_func(
        "Envelope.from_json",
        lambda: Envelope.from_json(json_str),
        iterations=BENCHMARK_ITERATIONS
    )

    # --- 集成管道测试 ---
    engine2 = RuleEngine(cache_capacity=10000)
    engine2.add_keyword_rule(["订单", "取消"], case_sensitive=False)
    engine2.add_regex_rule(r"order-\d{6,}")
    engine2.add_msg_kind_rule(["text"])

    store2 = IdempotencyStore(max_size=100000, ttl_seconds=3600)
    limiter2 = SlidingWindowRateLimiter(max_per_window=1000, window_seconds=60.0)

    pipe_texts = [f"我要取消订单order-{i:06d}" for i in range(SMALL_BATCH)]
    pipe_types = ["dingtalk.message"] * SMALL_BATCH
    pipe_msg_kinds = [["text"]] * SMALL_BATCH

    def run_pipeline():
        for i in range(SMALL_BATCH):
            limiter2.check("dingtalk", f"user_{i % 50}")
            result = store2.claim(f"msg_{i}")
            if result.claimed:
                matches = engine2.match_batch([pipe_texts[i]], [pipe_types[i]], [pipe_msg_kinds[i]])
                if matches and matches[0]:
                    store2.complete(f"msg_{i}", result.generation)

    results["integration_pipeline"] = _bench_func(
        "Integration pipeline (100 msgs)",
        run_pipeline,
        iterations=BENCHMARK_ITERATIONS
    )

    return results


def _bench_func(
    name: str,
    func: Callable,
    iterations: int = 5
) -> BenchmarkResult:
    """对函数进行基准测试"""
    gc.collect()
    gc.disable()

    times = []
    for _ in range(iterations):
        start = time.perf_counter_ns()
        func()
        end = time.perf_counter_ns()
        times.append(end - start)

    gc.enable()

    times.sort()
    mean_ns = sum(times) / len(times)
    median_ns = times[len(times) // 2]
    std_ns = (sum((t - mean_ns) ** 2 for t in times) / len(times)) ** 0.5
    min_ns = min(times)
    max_ns = max(times)

    return BenchmarkResult(
        name=name,
        mean_ns=mean_ns,
        median_ns=median_ns,
        std_ns=std_ns,
        min_ns=min_ns,
        max_ns=max_ns,
        ops_per_sec=1_000_000_000 / mean_ns if mean_ns > 0 else 0
    )


# ============================================================================
# 优化分析
# ============================================================================

def analyze_optimization_opportunities() -> list[dict]:
    """分析代码找出可优化的机会"""
    opportunities = []

    # 读取源文件
    files_to_analyze = {
        "rule_engine": SRC_DIR / "rule_engine.rs",
        "idempotency": SRC_DIR / "idempotency.rs",
        "rate_limiter": SRC_DIR / "rate_limiter.rs",
        "envelope": SRC_DIR / "envelope.rs",
    }

    for module, path in files_to_analyze.items():
        if not path.exists():
            continue

        content = path.read_text(encoding="utf-8")

        # 分析各个优化点
        # 1. 检查是否有未优化的 clone()
        if ".clone()" in content:
            clone_count = content.count(".clone()")
            opportunities.append({
                "module": module,
                "type": "clone_elimination",
                "description": f"发现 {clone_count} 处 .clone() 调用",
                "priority": "medium",
                "file": str(path.relative_to(PROJECT_ROOT))
            })

        # 2. 检查是否有未优化的 HashMap
        if "std::collections::HashMap" in content and "ahash" not in content:
            opportunities.append({
                "module": module,
                "type": "hashmap_optimization",
                "description": "使用 std HashMap 可替换为 ahash::AHashMap",
                "priority": "high",
                "file": str(path.relative_to(PROJECT_ROOT))
            })

        # 3. 检查是否有未内联的函数
        if "fn " in content and "#[inline]" not in content:
            fn_count = content.count("fn ")
            opportunities.append({
                "module": module,
                "type": "inline_hint",
                "description": f"有 {fn_count} 个函数可能需要 #[inline]",
                "priority": "low",
                "file": str(path.relative_to(PROJECT_ROOT))
            })

        # 4. 检查 Vec 预分配
        if "Vec::new()" in content and "Vec::with_capacity" not in content:
            opportunities.append({
                "module": module,
                "type": "vec_preallocation",
                "description": "发现 Vec::new() 可考虑预分配容量",
                "priority": "medium",
                "file": str(path.relative_to(PROJECT_ROOT))
            })

        # 5. 检查字符串操作
        if ".to_string()" in content or ".to_lowercase()" in content:
            opportunities.append({
                "module": module,
                "type": "string_optimization",
                "description": "发现重复的字符串转换操作",
                "priority": "medium",
                "file": str(path.relative_to(PROJECT_ROOT))
            })

    # 根据优先级排序
    priority_order = {"high": 0, "medium": 1, "low": 2}
    opportunities.sort(key=lambda x: priority_order.get(x["priority"], 3))

    return opportunities


# ============================================================================
# 优化应用
# ============================================================================

class OptimizationApplicator:
    """应用代码优化的类"""

    def __init__(self):
        self.changes = []

    def apply_optimization(self, opt_type: str, module: str, file_path: Path) -> bool:
        """根据优化类型应用优化"""
        if not file_path.exists():
            return False

        content = file_path.read_text(encoding="utf-8")
        original = content

        if opt_type == "clone_elimination":
            content = self._optimize_clones(content, module)
        elif opt_type == "hashmap_optimization":
            content = self._optimize_hashmap(content)
        elif opt_type == "vec_preallocation":
            content = self._optimize_vec(content)
        elif opt_type == "string_optimization":
            content = self._optimize_strings(content)

        if content != original:
            file_path.write_text(content, encoding="utf-8")
            self.changes.append({
                "type": opt_type,
                "module": module,
                "file": str(file_path.relative_to(PROJECT_ROOT))
            })
            return True

        return False

    def _optimize_clones(self, content: str, module: str) -> str:
        """优化不必要的 clone"""
        # 规则引擎中的缓存查找后 clone
        if module == "rule_engine":
            # 替换 `output.push(cached.clone())` 为使用引用或引用计数
            content = content.replace(
                "output.push(cached.clone())",
                "output.push(cached)"
            )

        return content

    def _optimize_hashmap(self, content: str) -> str:
        """将 std HashMap 替换为 AHashMap"""
        # 在 use 语句中添加 ahash
        if "use std::collections::HashMap;" in content:
            content = content.replace(
                "use std::collections::HashMap;",
                "use ahash::AHashMap;"
            )
        return content

    def _optimize_vec(self, content: str) -> str:
        """优化 Vec 分配"""
        # 某些情况下可以添加容量提示
        return content

    def _optimize_strings(self, content: str) -> str:
        """优化字符串操作"""
        # 使用 Cow<str> 避免不必要的分配
        return content

    def rollback(self, changes: list[str]):
        """回滚更改（通过 git）"""
        if changes:
            subprocess.run(
                ["git", "checkout", "--"] + changes,
                cwd=PROJECT_ROOT,
                capture_output=True
            )


# ============================================================================
# 编译和测试
# ============================================================================

def compile_corecore() -> tuple[bool, str]:
    """编译 corecore，返回 (是否成功, 错误信息)"""
    print("\n  正在编译 corecore (release 模式)...")

    result = subprocess.run(
        ["maturin", "develop", "--release"],
        cwd=CORECORE_DIR,
        capture_output=True,
        text=True
    )

    if result.returncode != 0:
        return False, result.stderr

    return True, ""


def run_tests() -> tuple[bool, str]:
    """运行 corecore 测试"""
    print("\n  正在运行测试...")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "corecore/tests/test_core.py", "-v", "-x"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True
    )

    return result.returncode == 0, result.stdout + result.stderr


def run_all_tests() -> tuple[bool, str]:
    """运行全部测试"""
    print("\n  正在运行全部测试...")

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-v", "--tb=short", "-x"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True
    )

    return result.returncode == 0, result.stdout + result.stderr


# ============================================================================
# 优化循环主逻辑
# ============================================================================

def run_optimization_loop():
    """运行完整的优化循环"""
    print("=" * 70)
    print("Corecore 自动性能优化")
    print("=" * 70)
    print(f"时间: {datetime.now().isoformat()}")
    print(f"改善阈值: {IMPROVEMENT_THRESHOLD * 100}%")
    print(f"连续失败限制: {CONSECUTIVE_FAILURES_LIMIT} 次")
    print()

    results_history = []
    consecutive_failures = 0
    iteration = 0

    # 保存初始状态
    print("保存初始代码状态...")
    subprocess.run(["git", "add", "-A"], cwd=PROJECT_ROOT, capture_output=True)
    subprocess.run(
        ["git", "stash", "push", "-m", "auto_optimize_backup"],
        cwd=PROJECT_ROOT,
        capture_output=True
    )

    while consecutive_failures < CONSECUTIVE_FAILURES_LIMIT:
        iteration += 1
        print(f"\n{'=' * 70}")
        print(f"优化迭代 #{iteration}")
        print("=" * 70)

        opt_result = OptimizationResult(
            iteration=iteration,
            timestamp=datetime.now().isoformat(),
            duration_seconds=0
        )

        start_time = time.time()

        # 1. 运行基准测试
        print("\n[1/5] 运行基准测试...")
        try:
            baseline = run_corecore_benchmark()
            opt_result.baseline = {k: v for k, v in baseline.items()}
        except Exception as e:
            print(f"  基准测试失败: {e}")
            consecutive_failures += 1
            continue

        # 打印基准结果
        print("  基准测试结果:")
        for name, result in baseline.items():
            print(f"    {name}: {result.mean_ns/1000:.2f} µs ({result.ops_per_sec:.0f} ops/s)")

        # 2. 分析优化机会
        print("\n[2/5] 分析优化机会...")
        opportunities = analyze_optimization_opportunities()
        print(f"  发现 {len(opportunities)} 个优化机会:")
        for i, opt in enumerate(opportunities[:5], 1):
            print(f"    {i}. [{opt['priority']}] {opt['description']} ({opt['module']})")

        if not opportunities:
            print("  没有发现更多优化机会")
            consecutive_failures += 1
            continue

        # 3. 应用最高优先级的优化
        print("\n[3/5] 应用优化...")
        applicator = OptimizationApplicator()
        applied_any = False

        for opt in opportunities[:3]:  # 每次最多尝试 3 个优化
            file_path = PROJECT_ROOT / opt["file"]
            if applicator.apply_optimization(opt["type"], opt["module"], file_path):
                print(f"  ✓ 应用: {opt['description']}")
                applied_any = True
                opt_result.code_changes.append(opt['description'])

        if not applied_any:
            print("  没有可应用的优化")
            consecutive_failures += 1
            continue

        # 4. 编译
        print("\n[4/5] 编译...")
        compile_success, compile_error = compile_corecore()

        if not compile_success:
            print(f"  ✗ 编译失败: {compile_error[:500]}")
            applicator.rollback([c["file"] for c in applicator.changes])
            consecutive_failures += 1
            continue

        print("  ✓ 编译成功")

        # 5. 运行测试
        print("\n[5/5] 运行测试...")
        test_success, test_output = run_tests()

        if not test_success:
            print(f"  ✗ 测试失败，回滚更改")
            applicator.rollback([c["file"] for c in applicator.changes])
            consecutive_failures += 1
            continue

        print("  ✓ 测试通过")

        # 6. 重新运行基准测试
        print("\n[6/6] 重新运行基准测试...")
        try:
            after_bench = run_corecore_benchmark()
            opt_result.after = {k: v for k, v in after_bench.items()}
        except Exception as e:
            print(f"  基准测试失败: {e}")
            applicator.rollback([c["file"] for c in applicator.changes])
            consecutive_failures += 1
            continue

        # 计算改善
        total_improvement = 0
        improvements = {}
        for key in opt_result.baseline:
            if key in opt_result.after:
                before = opt_result.baseline[key].mean_ns
                after = opt_result.after[key].mean_ns
                improvement = (before - after) / before
                improvements[key] = improvement
                total_improvement += improvement

                if improvement > IMPROVEMENT_THRESHOLD:
                    print(f"    {key}: {improvement*100:.2f}% 改善")
                elif improvement < -IMPROVEMENT_THRESHOLD:
                    print(f"    {key}: {abs(improvement)*100:.2f}% 退化 ⚠️")
                else:
                    print(f"    {key}: {improvement*100:.2f}% 无显著变化")

        avg_improvement = total_improvement / len(improvements) if improvements else 0
        opt_result.improvements = improvements
        opt_result.duration_seconds = time.time() - start_time

        print(f"\n  平均改善: {avg_improvement*100:.2f}%")

        # 判断是否有效改善
        if avg_improvement > IMPROVEMENT_THRESHOLD:
            print(f"  ✓ 优化有效！连续失败计数重置")
            consecutive_failures = 0

            # 保存成功的优化
            results_history.append(opt_result)
            _save_optimization_result(opt_result)

            # 提交更改
            _commit_changes(opt_result)

        else:
            print(f"  ✗ 改善不足 ({avg_improvement*100:.2f}% < {IMPROVEMENT_THRESHOLD*100}%)")
            consecutive_failures += 1

            # 回滚不有效的更改
            applicator.rollback([c["file"] for c in applicator.changes])

        # 打印剩余失败次数
        remaining = CONSECUTIVE_FAILURES_LIMIT - consecutive_failures
        print(f"\n  剩余尝试次数: {remaining}/{CONSECUTIVE_FAILURES_LIMIT}")

    # 清理备份
    subprocess.run(
        ["git", "stash", "drop"],
        cwd=PROJECT_ROOT,
        capture_output=True
    )

    # 打印总结
    print("\n" + "=" * 70)
    print("优化完成")
    print("=" * 70)
    print(f"总迭代次数: {iteration}")
    print(f"成功优化次数: {len(results_history)}")
    print(f"代码更改次数: {sum(len(r.code_changes) for r in results_history)}")

    if results_history:
        print("\n成功优化详情:")
        for r in results_history:
            print(f"  迭代 #{r.iteration}:")
            for change in r.code_changes:
                print(f"    - {change}")

    # 再次运行最终基准测试
    print("\n最终基准测试:")
    try:
        final_baseline = run_corecore_benchmark()
        for name, result in final_baseline.items():
            print(f"  {name}: {result.mean_ns/1000:.2f} µs ({result.ops_per_sec:.0f} ops/s)")
    except Exception as e:
        print(f"  基准测试失败: {e}")

    return results_history


def _save_optimization_result(result: OptimizationResult):
    """保存优化结果到 JSON"""
    history_file = CORECORE_DIR / "benchmarks" / "optimization_history.json"
    history = []

    if history_file.exists():
        try:
            history = json.loads(history_file.read_text(encoding="utf-8"))
        except:
            pass

    record = {
        "iteration": result.iteration,
        "timestamp": result.timestamp,
        "duration_seconds": result.duration_seconds,
        "code_changes": result.code_changes,
        "improvements": {k: float(v) for k, v in result.improvements.items()},
        "test_passed": result.test_passed,
    }

    history.append(record)
    history_file.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


def _commit_changes(result: OptimizationResult):
    """提交优化更改"""
    commit_msg = f"perf: optimization iteration #{result.iteration}\n\n"
    commit_msg += f"Changes: {', '.join(result.code_changes)}\n"
    commit_msg += f"Improvements: {result.improvements}"

    subprocess.run(
        ["git", "add", "-A"],
        cwd=PROJECT_ROOT,
        capture_output=True
    )
    subprocess.run(
        ["git", "commit", "-m", commit_msg],
        cwd=PROJECT_ROOT,
        capture_output=True
    )


# ============================================================================
# 入口
# ============================================================================

if __name__ == "__main__":
    run_optimization_loop()
