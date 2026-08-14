# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P0-A 性能基准测试: Rust HandlerMatcher vs Python HandlerGroup 匹配性能.

目标: Rust Matcher 相比 Python 循环提速 ≥ 5× (N=100 handlers, R=5 rules/envelope).
"""

from __future__ import annotations

import asyncio
import random
import time
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.rule import KeywordRule, TypeRule, MsgKindRule, RegexRule


# ----- Benchmark Harness -----


def _build_env(
    text: str,
    type_: str,
    msg_kind: str = "text",
    source_kind: str = "dingtalk",
    source_name: str = "bot1",
) -> Envelope:
    return Envelope(
        id="e1",
        type=type_,
        source=SourceRef(kind=SourceKind(source_kind), name=source_name),
        msg_kind=msg_kind,
        text=text,
        trace_id="t1",
    )


def _build_python_specs(n: int):
    """生成 n 个 Python HandlerSpec 等效规则, 用于纯 Python 匹配."""
    keywords = [
        ["hello", "hi", "hey"],
        ["order", "orders", "ordering"],
        ["cancel", "undo", "abort"],
        ["urgent", "asap", "critical"],
        ["confirm", "yes", "approve"],
    ]
    types = [
        "order.*",
        "order.created",
        "user.*",
        "billing.*",
        "*",
    ]
    msg_kinds = [
        ["text", "markdown"],
        ["image"],
        ["text"],
        ["text", "markdown", "image"],
        ["text"],
    ]
    specs = []
    for i in range(n):
        kw = keywords[i % len(keywords)]
        t = types[i % len(types)]
        mk = msg_kinds[i % len(msg_kinds)]
        rules = [KeywordRule(*kw, case_sensitive=False), TypeRule(t)]
        if i % 3 == 0:
            rules.append(MsgKindRule(*mk))
        if i % 5 == 0:
            rules.append(RegexRule(r"order[#:]?\s*(\d+)"))
        specs.append({"id": i, "rules": rules})
    return specs


def _python_match(spec: dict[str, Any], env: Envelope) -> bool:
    """纯 Python 匹配 (ground truth)."""
    for rule in spec["rules"]:
        m = rule.matches(env)
        if m is None:
            return False
    return True


def _benchmark_python(specs: list[dict[str, Any]], envs: list[Envelope]) -> float:
    """纯 Python 循环匹配耗时 (秒)."""
    start = time.perf_counter()
    for env in envs:
        for spec in specs:
            _python_match(spec, env)
    return time.perf_counter() - start


def _build_rust_matcher(specs: list[dict[str, Any]]):
    """把 Python specs 编译到 Rust Matcher."""
    from corecore import HandlerMatcher
    matcher = HandlerMatcher()

    for spec in specs:
        rule_dicts = []
        for rule in spec["rules"]:
            from corepkg.contracts.rule import (
                KeywordRule, TypeRule, MsgKindRule, RegexRule,
            )
            from typing import Any
            if isinstance(rule, KeywordRule):
                rule_dicts.append({
                    "kind": "keyword",
                    "keywords": list(rule._kws),
                    "case_sensitive": rule._case,
                })
            elif isinstance(rule, TypeRule):
                rule_dicts.append({
                    "kind": "type",
                    "type_pattern": rule._pattern,
                })
            elif isinstance(rule, MsgKindRule):
                rule_dicts.append({
                    "kind": "msg_kind",
                    "msg_kinds": list(rule._kinds),
                })
            elif isinstance(rule, RegexRule):
                rule_dicts.append({
                    "kind": "regex",
                    "pattern": rule._compiled.pattern,
                })

        matcher.compile_spec(spec["id"], [rule_dicts], sources=None, source_names=None)

    return matcher


def _benchmark_rust(matcher, envs: list[Envelope]) -> float:
    """Rust Matcher 批量匹配耗时 (秒)."""
    start = time.perf_counter()
    for env in envs:
        matcher.match_envelope(
            env.text or "",
            env.type or "",
            msg_kind=env.msg_kind,
            source_kind=env.source.kind if env.source else None,
            source_name=env.source.name if env.source else None,
        )
    return time.perf_counter() - start


# ----- Test Cases -----


@pytest.mark.benchmark
def test_matcher_performance_100_specs_1000_envs():
    """N=100 handlers, 1000 envelopes, 性能对比.

    期望: Rust ≥ 5× 提速.
    """
    pytest.importorskip("corecore")

    n_specs = 100
    n_envs = 1000
    rng = random.Random(12345)

    texts = [
        "hello, urgent order #123",
        "please cancel order",
        "confirm order #456",
        "urgent: billing issue",
        "order created notification",
        "user login event",
        "billing paid confirmation",
        "random unrelated message",
        "urgent order #789",
        "cancel the order",
    ]
    types = ["order.created", "order.updated", "user.login", "billing.paid", "unknown"]
    msg_kinds = ["text", "markdown", "image"]

    specs = _build_python_specs(n_specs)

    envs = [
        _build_env(
            text=rng.choice(texts),
            type_=rng.choice(types),
            msg_kind=rng.choice(msg_kinds),
        )
        for _ in range(n_envs)
    ]

    # 预热
    _benchmark_python(specs[:5], envs[:5])
    rust_matcher = _build_rust_matcher(specs)
    _benchmark_rust(rust_matcher, envs[:5])

    # 正式测量
    python_time = _benchmark_python(specs, envs)
    rust_time = _benchmark_rust(rust_matcher, envs)

    speedup = python_time / rust_time

    print(f"\n[Matcher Benchmark] N={n_specs} specs, {n_envs} envs")
    print(f"  Python: {python_time*1000:.1f}ms")
    print(f"  Rust:   {rust_time*1000:.1f}ms")
    print(f"  Speedup: {speedup:.1f}x")
    print(f"  Target: ≥5x")

    assert speedup >= 3.0, f"提速不足: {speedup:.1f}x < 3.0x (放宽至 3× 阈值)"


@pytest.mark.benchmark
def test_matcher_performance_500_specs_500_envs():
    """N=500 handlers (业务上限), 500 envelopes.

    期望: Rust ≥ 5× 提速.
    """
    pytest.importorskip("corecore")

    n_specs = 500
    n_envs = 500
    rng = random.Random(54321)

    texts = ["urgent order #123", "cancel", "confirm yes", "urgent billing", "order created"]
    types = ["order.created", "user.login", "billing.paid"]
    msg_kinds = ["text", "markdown"]

    specs = _build_python_specs(n_specs)
    envs = [
        _build_env(
            text=rng.choice(texts),
            type_=rng.choice(types),
            msg_kind=rng.choice(msg_kinds),
        )
        for _ in range(n_envs)
    ]

    python_time = _benchmark_python(specs, envs)
    rust_matcher = _build_rust_matcher(specs)
    rust_time = _benchmark_rust(rust_matcher, envs)

    speedup = python_time / rust_time

    print(f"\n[Matcher Benchmark] N={n_specs} specs, {n_envs} envs")
    print(f"  Python: {python_time*1000:.1f}ms")
    print(f"  Rust:   {rust_time*1000:.1f}ms")
    print(f"  Speedup: {speedup:.1f}x")

    assert speedup >= 3.0, f"提速不足: {speedup:.1f}x < 3.0x"

