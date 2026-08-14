# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
corecore 性能优化自动化框架

设计目标:
1. 建立性能基准测试
2. 系统性优化直到连续3次无进步
3. 追踪每个优化的影响

使用方式:
    python -m tests.benchmark.corepkg.corecore_optimizer
"""

from __future__ import annotations

import gc
import random
import time
import sys
import os
from dataclasses import dataclass, field
from typing import Any, Callable, TypeVar
from pathlib import Path

import corecore
from corecore import HandlerMatcher, IntentOrchestrator

T = TypeVar("T")


@dataclass
class BenchmarkResult:
    """单次基准测试结果"""
    name: str
    total_ms: float
    per_call_us: float
    throughput: float  # ops/sec
    improvement_pct: float = 0.0
    baseline_ms: float = 0.0


@dataclass
class OptimizationRound:
    """优化轮次"""
    round_num: int
    timestamp: str
    changes: list[str] = field(default_factory=list)
    results: dict[str, BenchmarkResult] = field(default_factory=dict)
    total_improvement_pct: float = 0.0
    notes: str = ""


class PerformanceOptimizer:
    """性能优化追踪器"""
    
    def __init__(self, output_dir: str = "benchmark_results"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        self.rounds: list[OptimizationRound] = []
        self.current_round: OptimizationRound | None = None
        self.no_improvement_streak = 0
        self.baselines: dict[str, float] = {}
        self.best_results: dict[str, float] = {}
        
    def start_round(self, round_num: int):
        """开始新一轮优化"""
        from datetime import datetime
        self.current_round = OptimizationRound(
            round_num=round_num,
            timestamp=datetime.now().isoformat()
        )
        
    def add_change(self, change: str):
        """记录本轮的优化变更"""
        if self.current_round:
            self.current_round.changes.append(change)
            
    def record_result(self, name: str, total_ms: float, throughput: float):
        """记录基准测试结果"""
        if not self.current_round:
            return
            
        per_call_us = (total_ms / 1000) * 1_000_000 if total_ms > 0 else 0
        
        # 计算相对于基线的改进
        if name not in self.baselines:
            self.baselines[name] = total_ms
            self.best_results[name] = total_ms
            improvement_pct = 0.0
        else:
            improvement_pct = (self.baselines[name] - total_ms) / self.baselines[name] * 100
            if total_ms < self.best_results[name]:
                self.best_results[name] = total_ms
                
        result = BenchmarkResult(
            name=name,
            total_ms=total_ms,
            per_call_us=per_call_us,
            throughput=throughput,
            improvement_pct=improvement_pct,
            baseline_ms=self.baselines[name]
        )
        self.current_round.results[name] = result
        
    def end_round(self) -> bool:
        """
        结束当前轮次，返回是否应该继续优化
        如果本轮有改进则返回True，否则返回False
        """
        if not self.current_round:
            return False
            
        # 计算总体改进
        if self.current_round.results:
            avg_improvement = sum(
                r.improvement_pct for r in self.current_round.results.values()
            ) / len(self.current_round.results)
            self.current_round.total_improvement_pct = avg_improvement
            
        self.rounds.append(self.current_round)
        
        # 检查是否有显著改进 (> 1%)
        has_improvement = any(
            r.improvement_pct > 1.0 for r in self.current_round.results.values()
        )
        
        if has_improvement:
            self.no_improvement_streak = 0
            print(f"  ✓ 本轮有改进 ({self.current_round.total_improvement_pct:.1f}%)")
        else:
            self.no_improvement_streak += 1
            print(f"  ✗ 本轮无显著改进 (连续 {self.no_improvement_streak}/3)")
            
        self._save_round_summary()
        
        # 如果连续3次无改进，停止
        if self.no_improvement_streak >= 3:
            print("\n" + "="*60)
            print("优化结束: 连续3次无显著改进")
            print("="*60)
            return False
            
        return True
        
    def _save_round_summary(self):
        """保存轮次摘要"""
        if not self.current_round:
            return
        print(f"\n--- 轮次 {self.current_round.round_num} 摘要 ---")
        print(f"  变更: {', '.join(self.current_round.changes) if self.current_round.changes else '无'}")
        for name, result in self.current_round.results.items():
            arrow = "↑" if result.improvement_pct > 0 else "↓" if result.improvement_pct < 0 else "="
            print(f"  {name}: {result.total_ms:.2f}ms ({result.improvement_pct:+.1f}% {arrow})")


def time_it(func: Callable[..., T], iterations: int = 1, warmup: int = 0) -> tuple[float, T]:
    """计时函数执行"""
    if warmup > 0:
        for _ in range(warmup):
            _ = func()
    
    gc.disable()
    try:
        start = time.perf_counter()
        result = None
        for _ in range(iterations):
            result = func()
        elapsed = time.perf_counter() - start
        return elapsed, result
    finally:
        gc.enable()


def benchmark(name: str, func: Callable, iterations: int = 100, warmup: int = 3) -> tuple[float, float, float]:
    """运行基准测试并返回 (elapsed_ms, per_call_us, throughput)"""
    gc.collect()
    elapsed, _ = time_it(func, iterations=iterations, warmup=warmup)
    elapsed_ms = elapsed * 1000
    per_call_us = (elapsed / iterations) * 1_000_000
    throughput = iterations / elapsed if elapsed > 0 else 0
    return elapsed_ms, per_call_us, throughput


# =============================================================================
# Benchmark Functions
# =============================================================================

def build_matcher(n_specs: int, n_rules_per_spec: int = 3, case_sensitive: bool = False):
    """构建测试用 HandlerMatcher"""
    matcher = HandlerMatcher()
    keywords_list = [
        ["hello", "hi", "hey"],
        ["order", "orders", "cancel"],
        ["urgent", "asap"],
        ["confirm", "yes"],
        ["error", "failed"],
    ]
    
    for spec_id in range(n_specs):
        rules = []
        for rule_idx in range(n_rules_per_spec):
            kw_idx = (spec_id + rule_idx) % len(keywords_list)
            kw_list = keywords_list[kw_idx]
            # 区分大小写测试用大写
            if case_sensitive:
                kw_list = [k.upper() for k in kw_list]
            rules.append({
                "kind": "keyword",
                "keywords": kw_list,
                "case_sensitive": case_sensitive,
            })
        matcher.compile_spec(spec_id, [rules], sources=None, source_names=None)
    return matcher


def generate_envs(n: int, rng: random.Random, vary_texts: bool = True) -> list[dict]:
    """生成测试信封"""
    texts = [
        "hello urgent order #123",
        "please cancel order #456",
        "confirm payment",
        "urgent: billing issue",
        "order created notification",
        "random message here",
        "urgent order #789",
        "error in processing",
        "hello there",
        "order update received",
    ]
    types = ["order.created", "order.updated", "user.login", "billing.paid"]
    msg_kinds = ["text", "markdown", "image"]
    
    return [
        {
            "text": rng.choice(texts) if vary_texts else texts[0],
            "type": rng.choice(types),
            "msg_kind": rng.choice(msg_kinds),
            "source_kind": "dingtalk",
            "source_name": f"bot{rng.randint(1, 5)}",
        }
        for _ in range(n)
    ]


def benchmark_matcher_single(matcher: HandlerMatcher, envs: list[dict], iterations: int = 10):
    """单个 matcher 的 match_envelope 基准测试"""
    def run():
        for _ in range(iterations):
            for env in envs:
                matcher.match_envelope(
                    env["text"],
                    env["type"],
                    msg_kind=env.get("msg_kind"),
                    source_kind=env.get("source_kind"),
                    source_name=env.get("source_name"),
                )
    
    n_ops = iterations * len(envs)
    elapsed_ms, per_call_us, throughput = benchmark(
        "match_envelope", run, iterations=1, warmup=2
    )
    return elapsed_ms, n_ops / (elapsed_ms / 1000)  # throughput = ops/sec


def benchmark_matcher_with_capture(matcher: HandlerMatcher, envs: list[dict], iterations: int = 10):
    """带捕获的 match_envelope 基准测试"""
    def run():
        for _ in range(iterations):
            for env in envs:
                matcher.match_envelope_with_capture(
                    env["text"],
                    env["type"],
                    msg_kind=env.get("msg_kind"),
                    source_kind=env.get("source_kind"),
                    source_name=env.get("source_name"),
                )
    
    n_ops = iterations * len(envs)
    elapsed_ms, per_call_us, throughput = benchmark(
        "match_envelope_with_capture", run, iterations=1, warmup=2
    )
    return elapsed_ms, n_ops / (elapsed_ms / 1000)


def benchmark_orchestrator_plan(intents: list[dict], n_intents: int, iterations: int = 100):
    """IntentOrchestrator.plan() 基准测试"""
    orch = IntentOrchestrator()
    
    def run():
        for _ in range(iterations):
            orch.plan(intents, "default_bot")
    
    elapsed_ms, per_call_us, throughput = benchmark(
        f"orchestrator_plan({n_intents})", run, iterations=1, warmup=5
    )
    return elapsed_ms, throughput


def benchmark_lowercase(texts: list[str], n_specs: int = 100, iterations: int = 10):
    """lowercase 操作基准测试（关键热点）"""
    matcher = build_matcher(n_specs, n_rules_per_spec=3)
    n_ops = iterations * len(texts)
    
    def run():
        for _ in range(iterations):
            for text in texts:
                matcher.match_envelope(text, "order.created")
    
    elapsed_ms, per_call_us, throughput = benchmark(
        f"lowercase_texts({n_specs}specs)", run, iterations=1, warmup=2
    )
    return elapsed_ms, throughput


def benchmark_repeated_texts(text: str, n_specs: int = 100, iterations: int = 10):
    """重复文本基准测试（测试缓存效果）"""
    matcher = build_matcher(n_specs, n_rules_per_spec=3)
    n_ops = iterations
    
    def run():
        for _ in range(iterations):
            matcher.match_envelope(text, "order.created")
    
    elapsed_ms, per_call_us, throughput = benchmark(
        "repeated_text_cache", run, iterations=1, warmup=5
    )
    return elapsed_ms, throughput


def benchmark_batch_compile(n_specs: int, n_rules: int = 3, iterations: int = 10):
    """批量编译基准测试"""
    n_ops = iterations
    
    def run():
        for _ in range(iterations):
            matcher = build_matcher(n_specs, n_rules)
    
    elapsed_ms, per_call_us, throughput = benchmark(
        f"batch_compile({n_specs}specs)", run, iterations=1, warmup=2
    )
    return elapsed_ms, throughput


# =============================================================================
# Main Optimization Loop
# =============================================================================

def run_full_benchmark_suite(optimizer: PerformanceOptimizer, scenario: str = "standard"):
    """运行完整基准测试套件"""
    rng = random.Random(42)
    
    print(f"\n{'='*60}")
    print(f"运行基准测试套件: {scenario}")
    print(f"{'='*60}")
    
    # 场景配置
    if scenario == "standard":
        configs = [
            (100, 1000),   # n_specs, n_envs
            (500, 500),
            (1000, 200),
        ]
    elif scenario == "large_scale":
        configs = [
            (1000, 1000),
            (2000, 500),
            (5000, 200),
        ]
    else:
        configs = [(100, 1000)]
    
    for n_specs, n_envs in configs:
        print(f"\n[Scenario: {n_specs} specs, {n_envs} envelopes]")
        
        matcher = build_matcher(n_specs, n_rules_per_spec=3)
        envs = generate_envs(n_envs, rng)
        
        # Warmup
        for env in envs[:10]:
            matcher.match_envelope(env["text"], env["type"])
        
        # match_envelope
        elapsed_ms, throughput = benchmark_matcher_single(matcher, envs)
        optimizer.record_result(f"match_{n_specs}s_{n_envs}e", elapsed_ms, throughput)
        print(f"  match_envelope: {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")
        
        # match_envelope_with_capture
        elapsed_ms, throughput = benchmark_matcher_with_capture(matcher, envs)
        optimizer.record_result(f"match_cap_{n_specs}s_{n_envs}e", elapsed_ms, throughput)
        print(f"  with_capture: {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")
    
    # Orchestrator benchmarks
    print(f"\n[IntentOrchestrator benchmarks]")
    for n_intents in [10, 50, 100, 500]:
        intents = [
            {
                "kind": random.choice(["send_text", "send_image", "send_file"]),
                "target": f"bot{random.randint(1, 5)}",
            }
            for _ in range(n_intents)
        ]
        elapsed_ms, throughput = benchmark_orchestrator_plan(intents, n_intents)
        optimizer.record_result(f"orch_plan_{n_intents}", elapsed_ms, throughput)
        print(f"  plan({n_intents}): {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")
    
    # Special benchmarks
    print(f"\n[Special benchmarks]")
    
    # Short texts (cache friendly)
    short_texts = ["hi", "ok", "yes", "no", "cancel"] * 200
    elapsed_ms, throughput = benchmark_lowercase(short_texts, n_specs=100)
    optimizer.record_result("short_texts", elapsed_ms, throughput)
    print(f"  short_texts: {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")
    
    # Long texts (cache misses)
    long_texts = [
        "This is a very long message that exceeds the small string threshold and "
        "should trigger heap allocation in the lowercase operation."
    ] * 1000
    elapsed_ms, throughput = benchmark_lowercase(long_texts, n_specs=100)
    optimizer.record_result("long_texts", elapsed_ms, throughput)
    print(f"  long_texts: {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")
    
    # Repeated texts (100% cache hits)
    elapsed_ms, throughput = benchmark_repeated_texts("hello urgent order #123", n_specs=100)
    optimizer.record_result("repeated_text", elapsed_ms, throughput)
    print(f"  repeated_text: {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")
    
    # Batch compile
    elapsed_ms, throughput = benchmark_batch_compile(100)
    optimizer.record_result("batch_compile_100", elapsed_ms, throughput)
    print(f"  batch_compile(100): {elapsed_ms:.2f}ms ({throughput:.0f}/sec)")


def print_summary(optimizer: PerformanceOptimizer):
    """打印优化总结"""
    print(f"\n{'='*60}")
    print("优化总结")
    print(f"{'='*60}")
    
    print(f"\n总共 {len(optimizer.rounds)} 轮优化")
    
    print(f"\n最佳性能 (相对于初始基线):")
    for name, baseline in optimizer.baselines.items():
        best = optimizer.best_results.get(name, baseline)
        improvement = (baseline - best) / baseline * 100
        print(f"  {name}: {best:.2f}ms ({improvement:+.1f}% vs {baseline:.2f}ms)")
    
    if optimizer.rounds:
        print(f"\n各轮改进:")
        for r in optimizer.rounds:
            arrow = "✓" if r.total_improvement_pct > 0 else "✗"
            changes_str = ", ".join(r.changes) if r.changes else "无变更"
            print(f"  Round {r.round_num}: {r.total_improvement_pct:+.1f}% ({arrow}) - {changes_str}")


def main():
    print("="*60)
    print("corecore 性能优化框架")
    print("="*60)
    print(f"Python: {sys.version}")
    
    # 检查 corecore 是否可用
    try:
        from corecore import HandlerMatcher
        print("✓ corecore 模块加载成功")
    except ImportError as e:
        print(f"✗ corecore 模块加载失败: {e}")
        print("  请先运行: cargo build --release (在 corecore 目录)")
        return 1
    
    optimizer = PerformanceOptimizer()
    
    # 运行初始基线
    optimizer.start_round(0)
    optimizer.add_change("基线")
    run_full_benchmark_suite(optimizer, "standard")
    should_continue = optimizer.end_round()
    
    if not should_continue:
        print_summary(optimizer)
        return 0
    
    # 后续优化轮次将通过实际代码修改触发
    # 这里只是展示框架，实际优化在 Rust 代码中进行
    print("\n" + "="*60)
    print("框架就绪")
    print("="*60)
    print("""
后续步骤:
1. 修改 corecore/src/ 中的 Rust 代码进行优化
2. 重新编译: cargo build --release (在 corecore 目录)
3. 重新运行本脚本获取新的基准数据
4. 比较各轮改进情况

已识别的潜在优化点:
- handler_matcher.rs: eval_hits_into 函数的 lowercase 优化
- rule_engine.rs: match_batch 的缓存策略优化
- 使用更快的小写转换算法
- 减少锁竞争
""")
    
    print_summary(optimizer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
