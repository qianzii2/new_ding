"""
最小值基准 - 多次测量取每项的最小值(避免系统负载影响)。

测量噪声分析:
- 系统负载变化 -> 中位数波动 2-3x
- 但最小值相对稳定 (单次最佳测量)
"""

from __future__ import annotations

import gc
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "corecore" / "benchmarks"))
# 兼容: corecore 通过 maturin develop 安装到 .venv
sys.path.insert(0, str(PROJECT_ROOT / ".venv" / "Lib" / "site-packages"))

from explore_optimize import BENCH_DEFS, FUNC_BY_KEY, BenchRow, BenchSnapshot


def run_bench_min(name: str, fn_key: str, iterations: int, warmup: int, repeats: int = 20) -> BenchRow:
    fn = FUNC_BY_KEY[fn_key]
    for _ in range(warmup):
        fn()
    gc.collect()
    gc.disable()
    times = []
    for _ in range(iterations * repeats):
        t0 = time.perf_counter_ns()
        fn()
        t1 = time.perf_counter_ns()
        times.append(t1 - t0)
    gc.enable()
    # 取最小的 1/4 的中位数（最少受系统波动影响）
    times.sort()
    best_count = max(1, len(times) // 4)
    best_times = times[:best_count]
    median = best_times[len(best_times) // 2]
    return BenchRow(
        name=name,
        times_ns=best_times,
        median_ns=median,
        mean_ns=sum(best_times) / len(best_times),
        min_ns=min(best_times),
        ops_per_sec=1e9 / (sum(best_times) / len(best_times)),
    )


def run_full_min() -> BenchSnapshot:
    rows = {}
    for name, desc, iters, warmup, fn_key, heavy in BENCH_DEFS:
        row = run_bench_min(name, fn_key, iters, warmup)
        rows[name] = row
        print(f"  {name:40s} {row.median_ns / 1000:>10.2f} μs  "
              f"({row.ops_per_sec:>10,.0f} ops/s)")
    return BenchSnapshot(rows=rows)


def run_full_min_triple() -> BenchSnapshot:
    """跑 3 轮取最小值中位数"""
    print("\n[Round 1/3]")
    r1 = run_full_min()
    print("\n[Round 2/3]")
    r2 = run_full_min()
    print("\n[Round 3/3]")
    r3 = run_full_min()
    print("\n[Final: median of mins]")
    rows = {}
    for name in r1.rows:
        medians = sorted([r1.rows[name].median_ns, r2.rows[name].median_ns, r3.rows[name].median_ns])
        median = medians[1]
        rows[name] = BenchRow(
            name=name,
            times_ns=[median],
            median_ns=median,
            mean_ns=median,
            min_ns=min(r1.rows[name].min_ns, r2.rows[name].min_ns, r3.rows[name].min_ns),
            ops_per_sec=1e9 / median,
        )
        print(f"  {name:40s} {median / 1000:>10.2f} μs  ({1e9 / median:>10,.0f} ops/s)")
    return BenchSnapshot(rows=rows)


if __name__ == "__main__":
    snap = run_full_min_triple()
    print(f"\nTOTAL: {snap.median_total() / 1e6:.2f} ms")
    out = Path(__file__).parent / "stable_baseline.json"
    out.write_text(json.dumps(
        {n: r.median_ns for n, r in snap.rows.items()},
        indent=2,
    ), encoding="utf-8")
    print(f"Saved to {out}")
