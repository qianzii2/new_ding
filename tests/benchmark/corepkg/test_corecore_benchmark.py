# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Comprehensive performance benchmark suite for corecore Rust module.

This script establishes baselines and measures optimization impact.
Uses uv to ensure correct environment.
"""

from __future__ import annotations

import gc
import random
import time
import sys
from typing import Any, Callable, TypeVar

import corecore
from corecore import HandlerMatcher, IntentOrchestrator


T = TypeVar("T")


def time_it(func: Callable[..., T], iterations: int = 1, warmup: int = 0) -> tuple[float, T]:
    """Time a function over multiple iterations, returning (elapsed_seconds, result)."""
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
    return elapsed, result


def benchmark(name: str, func: Callable, iterations: int = 100, warmup: int = 3):
    """Run a benchmark and print results."""
    gc.collect()
    elapsed, _ = time_it(func, iterations=iterations, warmup=warmup)
    per_call_us = (elapsed / iterations) * 1_000_000
    print(f"  {name}: {elapsed*1000:.2f}ms total, {per_call_us:.2f}us/call")
    return elapsed


# =============================================================================
# HandlerMatcher Benchmarks
# =============================================================================

def build_matcher(n_specs: int, n_rules_per_spec: int = 3):
    """Build a HandlerMatcher with n_specs and n_rules_per_spec rules each."""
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
            rules.append({
                "kind": "keyword",
                "keywords": keywords_list[kw_idx],
                "case_sensitive": False,
            })
        matcher.compile_spec(spec_id, [rules], sources=None, source_names=None)

    return matcher


def build_matcher_case_sensitive(n_specs: int, n_rules_per_spec: int = 3):
    """Build a HandlerMatcher with case_sensitive rules (optimization 1 test)."""
    matcher = HandlerMatcher()

    keywords_list = [
        ["URGENT", "ASAP"],
        ["ORDER", "ORDERS"],
        ["ERROR", "FAILED"],
        ["CONFIRM", "YES"],
        ["CANCEL", "REFUND"],
    ]

    for spec_id in range(n_specs):
        rules = []
        for rule_idx in range(n_rules_per_spec):
            kw_idx = (spec_id + rule_idx) % len(keywords_list)
            rules.append({
                "kind": "keyword",
                "keywords": keywords_list[kw_idx],
                "case_sensitive": True,  # 不需要 lowercase
            })
        matcher.compile_spec(spec_id, [rules], sources=None, source_names=None)

    return matcher


def benchmark_matcher_match(matcher: HandlerMatcher, envs: list[dict]) -> float:
    """Benchmark match_envelope calls."""
    def run():
        for env in envs:
            matcher.match_envelope(
                env["text"],
                env["type"],
                msg_kind=env.get("msg_kind"),
                source_kind=env.get("source_kind"),
                source_name=env.get("source_name"),
            )
    return run


def benchmark_matcher_with_capture(matcher: HandlerMatcher, envs: list[dict]) -> float:
    """Benchmark match_envelope_with_capture calls."""
    def run():
        for env in envs:
            matcher.match_envelope_with_capture(
                env["text"],
                env["type"],
                msg_kind=env.get("msg_kind"),
                source_kind=env.get("source_kind"),
                source_name=env.get("source_name"),
            )
    return run


def generate_envs(n: int, rng: random.Random) -> list[dict]:
    """Generate test envelopes."""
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
            "text": rng.choice(texts),
            "type": rng.choice(types),
            "msg_kind": rng.choice(msg_kinds),
            "source_kind": "dingtalk",
            "source_name": f"bot{rng.randint(1, 5)}",
        }
        for _ in range(n)
    ]


def run_matcher_benchmarks():
    """Run all HandlerMatcher benchmarks."""
    print("\n" + "=" * 60)
    print("HandlerMatcher Benchmarks")
    print("=" * 60)

    rng = random.Random(42)

    for n_specs, n_envs in [(100, 1000), (500, 500), (1000, 200)]:
        print(f"\n[Scenario: {n_specs} specs, {n_envs} envelopes]")

        matcher = build_matcher(n_specs, n_rules_per_spec=3)
        envs = generate_envs(n_envs, rng)

        # Warmup
        benchmark_matcher_match(matcher, envs[:10])()

        # Benchmark match_envelope
        print(f"\n  match_envelope ({n_envs} calls):")
        t = benchmark(f"  Total", lambda: benchmark_matcher_match(matcher, envs)(), iterations=10)
        print(f"    -> Throughput: {n_envs * 10 / t:.0f} matches/sec")

        # Benchmark with capture
        print(f"\n  match_envelope_with_capture ({n_envs} calls):")
        t = benchmark(f"  Total", lambda: benchmark_matcher_with_capture(matcher, envs)(), iterations=10)
        print(f"    -> Throughput: {n_envs * 10 / t:.0f} matches/sec")

        # Rule count info
        print(f"\n  Stats: {matcher.rule_count()} rules, {matcher.spec_count()} specs")


def run_matcher_optimization_benchmarks():
    """Run benchmarks for specific optimizations (1, 2, 3)."""
    print("\n" + "=" * 60)
    print("HandlerMatcher Optimization Benchmarks")
    print("=" * 60)

    rng = random.Random(42)

    # Optimization 1: Case-sensitive rules (no lowercase needed)
    print("\n[Optimization 1: Case-sensitive rules - no lowercase]")
    matcher_case_sens = build_matcher_case_sensitive(100, n_rules_per_spec=3)
    envs = generate_envs(1000, rng)

    t = benchmark(f"  Total", lambda: benchmark_matcher_match(matcher_case_sens, envs)(), iterations=10)
    print(f"    -> Throughput: {1000 * 10 / t:.0f} matches/sec")
    print(f"    Stats: {matcher_case_sens.rule_count()} rules, {matcher_case_sens.spec_count()} specs")

    # Optimization 2: Short text vs long text (SmallString impact)
    print("\n[Optimization 2: Short text vs long text (SmallString)]")

    short_texts = ["hi", "ok", "yes", "no", "cancel"] * 200  # < 32 bytes
    long_texts = [
        "This is a very long message that exceeds the small string threshold and should trigger heap allocation in the lowercase operation for proper testing of the SmallString optimization."
    ] * 1000

    matcher = build_matcher(100, n_rules_per_spec=3)

    def benchmark_short_texts():
        def run():
            for text in short_texts:
                matcher.match_envelope(text, "order.created")
        return run

    def benchmark_long_texts():
        def run():
            for text in long_texts:
                matcher.match_envelope(text, "order.created")
        return run

    print("\n  Short texts (< 32 bytes):")
    t = benchmark(f"  Total", benchmark_short_texts(), iterations=10)
    print(f"    -> Throughput: {len(short_texts) * 10 / t:.0f} matches/sec")

    print("\n  Long texts (> 32 bytes):")
    t = benchmark(f"  Total", benchmark_long_texts(), iterations=10)
    print(f"    -> Throughput: {len(long_texts) * 10 / t:.0f} matches/sec")

    # Optimization 3: Repeated texts (cache effectiveness)
    print("\n[Optimization 3: Repeated texts (lowercase cache)]")

    repeated_texts = ["hello urgent order #123"] * 1000  # Same text repeated

    def benchmark_repeated():
        def run():
            for text in repeated_texts:
                matcher.match_envelope(text, "order.created")
        return run

    print("\n  Same text repeated 1000 times:")
    t = benchmark(f"  Total", benchmark_repeated(), iterations=10)
    print(f"    -> Throughput: {1000 * 10 / t:.0f} matches/sec")
    print(f"    (Cache hit rate should be ~99.9% after first call)")


# =============================================================================
# IntentOrchestrator Benchmarks
# =============================================================================

def generate_intents(n: int, rng: random.Random) -> list[dict]:
    """Generate test intents."""
    kinds = ["send_text", "send_image", "send_file", "send_voice"]
    targets = ["bot1", "bot2", "bot3", "erp1", "erp2", "erp3"]

    return [
        {
            "kind": rng.choice(kinds),
            "target": rng.choice(targets),
        }
        for _ in range(n)
    ]


def benchmark_orchestrator_plan(orch: IntentOrchestrator, intents: list[dict], default_target: str | None) -> float:
    """Benchmark plan calls."""
    def run():
        for _ in range(100):
            orch.plan(intents, default_target)
    return run


def benchmark_breaker_check(orch: IntentOrchestrator, targets: list[str], iterations: int = 10000) -> float:
    """Benchmark check_breaker calls."""
    def run():
        for _ in range(iterations):
            for t in targets:
                orch.check_breaker(t)
    return run


def run_orchestrator_benchmarks():
    """Run all IntentOrchestrator benchmarks."""
    print("\n" + "=" * 60)
    print("IntentOrchestrator Benchmarks")
    print("=" * 60)

    rng = random.Random(123)

    for n_intents in [10, 50, 100, 500]:
        print(f"\n[Scenario: {n_intents} intents]")

        orch = IntentOrchestrator()
        intents = generate_intents(n_intents, rng)

        # Warmup
        orch.plan(intents, "default_bot")

        print(f"\n  plan() with default_target ({n_intents} intents, 100 iterations):")
        elapsed, _ = time_it(lambda: orch.plan(intents, "default_bot"), iterations=100, warmup=5)
        print(f"    Total: {elapsed*1000:.2f}ms, {(elapsed/100)*1_000_000:.2f}us/call")
        print(f"    -> Throughput: {100 * n_intents / elapsed:.0f} intents/sec")

    # Breaker benchmarks
    print(f"\n[Breaker benchmarks: 100 targets, 10000 iterations]")
    orch = IntentOrchestrator()
    targets = [f"target_{i}" for i in range(100)]

    # Pre-populate
    for t in targets:
        orch.record_failure(t)

    elapsed, _ = time_it(lambda: [orch.check_breaker(t) for t in targets], iterations=100, warmup=10)
    print(f"  check_breaker (100 targets x 100 iterations):")
    print(f"    Total: {elapsed*1000:.2f}ms")
    print(f"    Per call: {elapsed/(100*100)*1_000_000:.2f}us")


# =============================================================================
# Message Parsing Benchmarks
# =============================================================================

def run_envelope_parser_benchmarks():
    """Benchmark envelope parsing."""
    print("\n" + "=" * 60)
    print("Envelope Parser Benchmarks")
    print("=" * 60)

    from corecore import DingtalkMessageParser, ErpMessageParser

    dingtalk_parser = DingtalkMessageParser()
    erp_parser = ErpMessageParser()

    dingtalk_json = '{"msgtype":"text","text":{"content":"Hello! This is a test message."},"senderId":"uid123","senderNick":"TestUser","messageId":"msg001","extraField1":"value1","extraField2":"value2"}'

    erp_json = '{"type":"order_status","content":"Order #12345 has been shipped","from":"erp_system","fromName":"ERP System","id":"evt001","customField":"customValue"}'

    # Warmup
    for _ in range(10):
        dingtalk_parser.parse(dingtalk_json)
        erp_parser.parse(erp_json)

    # Benchmark dingtalk parsing
    def run_dingtalk():
        for _ in range(1000):
            dingtalk_parser.parse(dingtalk_json)

    def run_erp():
        for _ in range(1000):
            erp_parser.parse(erp_json)

    print("\n  DingtalkMessageParser.parse() - 1000 iterations:")
    elapsed, _ = time_it(run_dingtalk, iterations=1, warmup=0)
    print(f"    Total: {elapsed*1000:.2f}ms, {elapsed/1000*1_000_000:.2f}us/call")
    print(f"    -> Throughput: {1000/elapsed:.0f} parses/sec")

    print("\n  ErpMessageParser.parse() - 1000 iterations:")
    elapsed, _ = time_it(run_erp, iterations=1, warmup=0)
    print(f"    Total: {elapsed*1000:.2f}ms, {elapsed/1000*1_000_000:.2f}us/call")
    print(f"    -> Throughput: {1000/elapsed:.0f} parses/sec")


# =============================================================================
# Trace Serialization Benchmarks
# =============================================================================

def run_trace_benchmarks():
    """Benchmark trace serialization."""
    print("\n" + "=" * 60)
    print("Trace Serialization Benchmarks")
    print("=" * 60)

    from corecore import encode_intents, encode_send_result
    import tempfile
    import os

    intents_list = [
        {"kind": "send_text", "target": "bot1", "params": {"text": "Hello!"}},
        {"kind": "send_image", "target": "bot2", "params": {"url": "https://example.com/img.jpg"}},
        {"kind": "send_file", "target": "erp1", "params": {"filename": "report.pdf"}},
    ]

    # Convert to Python list for pyo3
    intents_py = intents_list

    print("\n  encode_intents() - 10000 iterations:")
    elapsed, _ = time_it(lambda: encode_intents(intents_py), iterations=10000, warmup=100)
    print(f"    Total: {elapsed*1000:.2f}ms")
    print(f"    Per call: {elapsed/10000*1_000_000:.2f}us")
    print(f"    -> Throughput: {10000/elapsed:.0f} encodes/sec")


# =============================================================================
# Main
# =============================================================================

def main():
    print("=" * 60)
    print("corecore Performance Benchmark Suite")
    print("=" * 60)
    print(f"Python: {sys.version}")
    print(f"corecore module loaded successfully")

    # Run all benchmarks
    run_matcher_benchmarks()
    run_matcher_optimization_benchmarks()  # NEW: Optimization-specific benchmarks
    run_orchestrator_benchmarks()
    run_envelope_parser_benchmarks()
    run_trace_benchmarks()

    print("\n" + "=" * 60)
    print("Benchmarks Complete")
    print("=" * 60)


if __name__ == "__main__":
    main()
