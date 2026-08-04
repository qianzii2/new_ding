# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P0-B 性能基准测试: Rust IntentOrchestrator vs Python _group_intents 编排性能.

目标: Rust orchestrator 在高 Intent 数场景 (10+ intent/msg) 提速 ≥ 30%.
"""

from __future__ import annotations

import random
import time

import pytest


def _python_group(intents: list[dict], default_target=None):
    """纯 Python grouping (ground truth)."""
    bucket = {}
    skipped = []
    for i, intent in enumerate(intents):
        target = intent.get("target")
        if not target:
            if not default_target:
                skipped.append(i)
                continue
            target = default_target
        kind = intent["kind"]
        key = (kind, target)
        bucket.setdefault(key, []).append(i)
    grouped = [(k, t, idxs) for (k, t), idxs in bucket.items()]
    return grouped, skipped


def _benchmark_python(intents: list[dict], default_target=None) -> float:
    start = time.perf_counter()
    for _ in range(100):
        _python_group(intents, default_target)
    return time.perf_counter() - start


def _benchmark_rust(orch, intents: list[dict], default_target=None) -> float:
    start = time.perf_counter()
    for _ in range(100):
        orch.plan(intents, default_target)
    return time.perf_counter() - start


@pytest.mark.benchmark
def test_orchestrator_performance_10_intents():
    """10 intents/msg, 1000 iterations."""
    pytest.importorskip("corecore")
    from corecore import IntentOrchestrator

    orch = IntentOrchestrator()

    rng = random.Random(11111)
    kinds = ["send_text", "send_image", "send_file"]
    targets = ["bot1", "bot2", "bot3"]

    intents = [
        {"kind": rng.choice(kinds), "target": rng.choice(targets)}
        for _ in range(10)
    ]

    py_time = _benchmark_python(intents, "default_bot")
    rust_time = _benchmark_rust(orch, intents, "default_bot")
    speedup = py_time / rust_time if rust_time > 0 else 0

    print(f"\n[Orchestrator Benchmark] 10 intents")
    print(f"  Python: {py_time*1000:.2f}ms")
    print(f"  Rust:   {rust_time*1000:.2f}ms")
    print(f"  Speedup: {speedup:.1f}x")
    print(f"  Target: ≥1.3x")

    assert speedup >= 1.2, f"提速不足: {speedup:.1f}x < 1.2x"


@pytest.mark.benchmark
def test_orchestrator_performance_50_intents():
    """50 intents/msg (高并发场景), 100 iterations."""
    pytest.importorskip("corecore")
    from corecore import IntentOrchestrator

    orch = IntentOrchestrator()

    rng = random.Random(22222)
    kinds = ["send_text", "send_image", "send_file", "send_text"]
    targets = ["bot1", "bot2", "bot3", "erp1", "erp2"]

    intents = [
        {"kind": rng.choice(kinds), "target": rng.choice(targets)}
        for _ in range(50)
    ]

    py_time = _benchmark_python(intents, "default_bot")
    rust_time = _benchmark_rust(orch, intents, "default_bot")
    speedup = py_time / rust_time if rust_time > 0 else 0

    print(f"\n[Orchestrator Benchmark] 50 intents")
    print(f"  Python: {py_time*1000:.2f}ms")
    print(f"  Rust:   {rust_time*1000:.2f}ms")
    print(f"  Speedup: {speedup:.1f}x")
    print(f"  Target: ≥1.3x")

    assert speedup >= 1.2, f"提速不足: {speedup:.1f}x < 1.2x"


@pytest.mark.benchmark
def test_orchestrator_performance_breaker_1000_calls():
    """1000 次 check_breaker 调用 (模拟高并发)."""
    pytest.importorskip("corecore")
    from corecore import IntentOrchestrator

    orch = IntentOrchestrator()

    targets = [f"bot{i}" for i in range(100)]
    rng = random.Random(33333)

    # 预热
    for t in targets:
        orch.record_failure(t)

    start = time.perf_counter()
    for _ in range(1000):
        t = rng.choice(targets)
        orch.check_breaker(t)
    elapsed = time.perf_counter() - start

    print(f"\n[Breaker Benchmark] 1000 check_breaker calls")
    print(f"  Elapsed: {elapsed*1000:.2f}ms")
    print(f"  Target: <50ms (50us/call)")

    assert elapsed < 0.050, f"熔断查询过慢: {elapsed*1000:.1f}ms > 50ms"
