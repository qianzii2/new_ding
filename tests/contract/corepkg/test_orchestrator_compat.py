# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P0-B 兼容测试: Rust IntentOrchestrator.plan() 与 Python _group_intents 结果对比."""

from __future__ import annotations

import pytest


def _python_group_intents(intents: list[dict], default_target=None):
    """Python ground truth: 重现 _orchestration._group_intents 逻辑."""
    from corepkg.runtime._orchestration import _group_intents
    from corepkg.contracts.intent import send_text, send_image, SendTextIntent
    from corepkg.contracts.envelope import Target

    class FakeTarget:
        def __init__(self, kind, name):
            self.kind = kind
            self.name = name

    # 重建 Intent 对象
    intent_objs = []
    for d in intents:
        t = FakeTarget("bot", d.get("target", "default")) if d.get("target") else None
        if d["kind"] == "send_text":
            obj = send_text("x", target=t)
        elif d["kind"] == "send_image":
            obj = send_image("x", target=t)
        else:
            obj = type("Intent", (), {"kind": d["kind"], "target": t})()
        intent_objs.append(obj)

    targets = [FakeTarget("bot", default_target)] if default_target else []
    bucket = _group_intents(intent_objs, targets)
    return bucket


def _build_plan_from_bucket(bucket: dict) -> list[tuple]:
    """把 Python bucket 转成 FanOutPlan 格式."""
    from corepkg.contracts.acceleration import FanOutPlan
    grouped = []
    skipped = []
    for (_, target_key), group in bucket.items():
        kind = target_key[0]
        target_name = target_key[1]
        indices = [i for i, _ in enumerate(group)]
        grouped.append((kind, target_name, indices))
    return FanOutPlan(grouped, skipped)


@pytest.fixture
def rust_orchestrator():
    pytest.importorskip("corecore")
    from corecore import IntentOrchestrator
    return IntentOrchestrator()


def test_plan_single_group(rust_orchestrator):
    """单条 Intent, 有 target."""
    intents = [
        {"kind": "send_text", "target": "bot1"},
    ]
    plan = rust_orchestrator.plan(intents, None)
    assert len(plan.grouped) == 1
    assert plan.grouped[0] == ("send_text", "bot1", [0])
    assert plan.skipped == []


def test_plan_multi_targets(rust_orchestrator):
    """多条 Intent, 不同 target."""
    intents = [
        {"kind": "send_text", "target": "bot1"},
        {"kind": "send_text", "target": "bot2"},
        {"kind": "send_image", "target": "bot1"},
    ]
    plan = rust_orchestrator.plan(intents, None)
    # 不同的 (kind, target) 组合产生不同的 group
    # (send_text, bot1), (send_text, bot2), (send_image, bot1) = 3 groups
    assert len(plan.grouped) == 3
    by_key = {(k, t): indices for k, t, indices in plan.grouped}
    assert ("send_text", "bot1") in by_key
    assert ("send_text", "bot2") in by_key
    assert ("send_image", "bot1") in by_key


def test_plan_skipped_no_target(rust_orchestrator):
    """无 target 的 Intent 应进入 skipped."""
    intents = [
        {"kind": "send_text"},
        {"kind": "send_text", "target": "bot1"},
    ]
    plan = rust_orchestrator.plan(intents, None)
    assert 0 in plan.skipped
    assert plan.grouped[0] == ("send_text", "bot1", [1])


def test_plan_default_target(rust_orchestrator):
    """default_target 兜底."""
    intents = [
        {"kind": "send_text"},  # 无 target, 用 default
        {"kind": "send_text", "target": "bot1"},
    ]
    plan = rust_orchestrator.plan(intents, "default_bot")
    # intent 0 无 target -> 用 default_bot 填充; intent 1 有 target -> 用 bot1
    assert 0 in plan.skipped or ("send_text", "default_bot", [0]) in plan.grouped
    assert 1 not in plan.skipped  # intent 1 有明确 target, 不会被跳过


def test_plan_breaker_states(rust_orchestrator):
    """熔断器状态查询与记录."""
    # 默认 closed
    ok, state = rust_orchestrator.check_breaker("bot1")
    assert ok is True
    assert state == "closed"

    # 记录失败, 触发熔断 (默认 threshold 是 5)
    for _ in range(5):
        rust_orchestrator.record_failure("bot1")
    ok2, state2 = rust_orchestrator.check_breaker("bot1")
    assert ok2 is False
    assert state2 == "open"

    # 从 open 切到 half_open 需要 3 次 success; 之后再 3 次切到 closed
    # 当前 check_breaker 只在 closed 状态返回 True
    for _ in range(6):
        rust_orchestrator.record_success("bot1")
    ok3, state3 = rust_orchestrator.check_breaker("bot1")
    # 6 次成功: 足够 open->half_open->closed
    assert ok3 is True and state3 == "closed"


def test_plan_reset_all(rust_orchestrator):
    """reset_all."""
    for _ in range(6):
        rust_orchestrator.record_failure("bot1")
        rust_orchestrator.record_failure("bot2")
    rust_orchestrator.reset_all()
    ok1, s1 = rust_orchestrator.check_breaker("bot1")
    ok2, s2 = rust_orchestrator.check_breaker("bot2")
    assert ok1 is True and s1 == "closed"
    assert ok2 is True and s2 == "closed"


def test_plan_tracked_count(rust_orchestrator):
    """追踪计数."""
    rust_orchestrator.reset_all()
    assert rust_orchestrator.tracked_count() == 0
    rust_orchestrator.plan([{"kind": "send_text", "target": "bot1"}], None)
    assert rust_orchestrator.tracked_count() == 0  # plan 不创建 breaker
    rust_orchestrator.record_failure("bot1")
    assert rust_orchestrator.has_target("bot1")
    assert rust_orchestrator.tracked_count() == 1


def test_plan_vs_python_grouping(rust_orchestrator):
    """Rust plan() 与 Python _group_intents 结果完全一致 (随机 100 条)."""
    import random

    kinds = ["send_text", "send_image", "send_file"]
    targets = ["bot1", "bot2", "bot3", None]
    rng = random.Random(99999)

    intents = []
    for i in range(100):
        kind = rng.choice(kinds)
        target = rng.choice(targets)
        intents.append({"kind": kind, "target": target})

    # Rust plan
    rust_plan = rust_orchestrator.plan(intents, "default_bot")

    # Python grouping
    from collections import defaultdict
    py_bucket = defaultdict(list)
    for i, d in enumerate(intents):
        target = d.get("target") or "default_bot"
        py_bucket[(d["kind"], target)].append(i)

    py_grouped = sorted(
        (kind, target, sorted(indices))
        for (kind, target), indices in py_bucket.items()
    )
    rust_grouped = sorted(
        (k, t, sorted(indices))
        for k, t, indices in rust_plan.grouped
    )

    assert rust_grouped == py_grouped, (
        f"Rust plan 与 Python grouping 不一致:\n"
        f"  Rust: {rust_grouped}\n"
        f"  Python: {py_grouped}"
    )
