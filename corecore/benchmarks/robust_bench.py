"""
超稳健的多轮基准 - 跑 3 轮取每项中位数的中位数。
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


def run_bench_stable(name: str, fn_key: str, iterations: int, warmup: int, repeats: int = 10) -> BenchRow:
    fn = FUNC_BY_KEY[fn_key]
    # warmup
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

    # 跳过前 1/4（最差的可能含冷启动），取后 3/4 的中位数
    times.sort()
    tail_start = len(times) // 4
    stable_times = times[tail_start:]
    median = stable_times[len(stable_times) // 2]
    return BenchRow(
        name=name,
        times_ns=stable_times,
        median_ns=median,
        mean_ns=sum(stable_times) / len(stable_times),
        min_ns=min(stable_times),
        ops_per_sec=1e9 / (sum(stable_times) / len(stable_times)),
    )


def run_full_stable() -> BenchSnapshot:
    rows = {}
    for name, desc, iters, warmup, fn_key, heavy in BENCH_DEFS:
        row = run_bench_stable(name, fn_key, iters, warmup)
        rows[name] = row
        print(f"  {name:40s} {row.median_ns / 1000:>10.2f} μs  "
              f"({row.ops_per_sec:>10,.0f} ops/s)")
    return BenchSnapshot(rows=rows)


def run_full_triple() -> BenchSnapshot:
    """跑 3 轮, 取每项中位数的中位数 (super stable)."""
    print("\n[Round 1/3]")
    r1 = run_full_stable()
    print("\n[Round 2/3]")
    r2 = run_full_stable()
    print("\n[Round 3/3]")
    r3 = run_full_stable()
    print("\n[Final: median of medians]")
    rows = {}
    for name in r1.rows:
        medians = sorted([r1.rows[name].median_ns, r2.rows[name].median_ns, r3.rows[name].median_ns])
        median = medians[1]
        # 重建 BenchRow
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
    snap = run_full_triple()
    print(f"\nTOTAL: {snap.median_total() / 1e6:.2f} ms")
    out = Path(__file__).parent / "stable_baseline.json"
    out.write_text(json.dumps(
        {n: r.median_ns for n, r in snap.rows.items()},
        indent=2,
    ), encoding="utf-8")
    print(f"Saved to {out}")
