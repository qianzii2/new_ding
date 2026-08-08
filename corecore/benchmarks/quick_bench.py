"""
快速基线测量 - 单次跑，返回所有 benchmark 的中位数 ns。
供优化探索使用。
"""

from __future__ import annotations

import gc
import json
import sys
import time
from pathlib import Path

# 让脚本独立运行
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "corecore" / "benchmarks"))

from explore_optimize import BENCH_DEFS, FUNC_BY_KEY, BenchRow, BenchSnapshot


def run_subset(filter_fn=None, iterations_override=None) -> BenchSnapshot:
    rows = {}
    for name, desc, iters, warmup, fn_key, heavy in BENCH_DEFS:
        if filter_fn and not filter_fn(name):
            continue
        actual_iters = iterations_override.get(name, iters) if iterations_override else iters
        fn = FUNC_BY_KEY[fn_key]
        for _ in range(warmup):
            fn()
        gc.collect()
        gc.disable()
        times = []
        for _ in range(actual_iters):
            t0 = time.perf_counter_ns()
            fn()
            t1 = time.perf_counter_ns()
            times.append(t1 - t0)
        gc.enable()
        rows[name] = BenchRow.from_times(name, times)
    return BenchSnapshot(rows=rows)


def print_snapshot(snap: BenchSnapshot, label: str = ""):
    print(f"\n{'─' * 70}")
    print(f"  {label}")
    print(f"{'─' * 70}")
    print(f"  {'name':42s}  {'median μs':>12s}  {'ops/s':>12s}  {'min μs':>10s}")
    for name, r in snap.rows.items():
        print(f"  {name:42s}  {r.median_ns / 1000:>12.2f}  {r.ops_per_sec:>12,.0f}  {r.min_ns / 1000:>10.2f}")
    total = snap.median_total()
    print(f"\n  TOTAL median: {total / 1e6:.2f} ms ({total / 1e3:.2f} μs)")
    return total


if __name__ == "__main__":
    snap = run_subset()
    print_snapshot(snap, "FULL BENCHMARK")
    out_path = Path(__file__).parent / "latest_baseline.json"
    out_path.write_text(json.dumps(
        {n: r.median_ns for n, r in snap.rows.items()},
        indent=2,
    ), encoding="utf-8")
    print(f"\nSaved baseline to {out_path}")