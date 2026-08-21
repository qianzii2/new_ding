# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: IntentOrchestrator + RuleEngine."""
from __future__ import annotations

import pytest
from corecore import IntentOrchestrator, RuleEngine


class TestIntentOrchestratorFFI:
    """IntentOrchestrator plan 分组语义."""

    def test_plan_groups_by_kind_and_target(self):
        orch = IntentOrchestrator()
        intents = [
            {"kind": "send_text", "target": "bot1"},
            {"kind": "send_text", "target": "bot1"},
            {"kind": "send_image", "target": "bot1"},
            {"kind": "send_text", "target": "bot2"},
        ]
        plan = orch.plan(intents)
        assert len(plan.grouped) == 3
        assert len(plan.skipped) == 0

    def test_plan_no_target_skipped(self):
        orch = IntentOrchestrator()
        intents = [
            {"kind": "audit_log"},
            {"kind": "send_text", "target": "bot1"},
        ]
        plan = orch.plan(intents)
        assert len(plan.skipped) == 1
        assert len(plan.grouped) == 1

    def test_plan_default_target(self):
        orch = IntentOrchestrator()
        intents = [
            {"kind": "send_text"},
            {"kind": "send_text"},
        ]
        plan = orch.plan(intents, default_target="default_bot")
        assert len(plan.skipped) == 0
        assert len(plan.grouped) == 1

    def test_plan_empty(self):
        orch = IntentOrchestrator()
        plan = orch.plan([])
        assert len(plan.grouped) == 0
        assert len(plan.skipped) == 0

    def test_record_success_and_failure(self):
        orch = IntentOrchestrator()
        orch.record_success("svc")
        orch.record_failure("svc")
        assert orch.has_target("svc")
        assert orch.tracked_count() == 1

    def test_check_breaker(self):
        orch = IntentOrchestrator()
        ok, state = orch.check_breaker("unknown")
        assert ok is True
        assert state == "closed"

    def test_reset_all(self):
        orch = IntentOrchestrator()
        orch.record_failure("svc")
        orch.reset_all()
        # reset_all 重置状态但不移除 target
        assert orch.has_target("svc")


class TestRuleEngineFFI:
    """RuleEngine 规则编译与匹配."""

    def test_create_engine(self):
        engine = RuleEngine(cache_capacity=1000)
        assert engine.rule_count() == 0

    def test_add_keyword(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
        assert engine.rule_count() == 1

    def test_add_regex(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_regex_rule(r"order-\d{6,}")
        assert engine.rule_count() == 1

    def test_add_type(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_type_rule("dingtalk.*")
        assert engine.rule_count() == 1

    def test_add_source(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_source_rule(kind="dingtalk", names=None)
        assert engine.rule_count() == 1

    def test_add_msg_kind(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_msg_kind_rule(["text", "image"])
        assert engine.rule_count() == 1

    def test_match_batch_keyword(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_keyword_rule(["订单"], case_sensitive=False)
        results = engine.match_batch(["我要查询订单"], ["dingtalk.message"])
        assert len(results) == 1
        assert results[0][0] is True

    def test_match_batch_miss(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_keyword_rule(["订单"], case_sensitive=False)
        results = engine.match_batch(["hello world"], ["dingtalk.message"])
        assert len(results) == 1
        assert results[0][0] is False

    def test_clear(self):
        from corecore import create_rule_engine
        engine = create_rule_engine()
        engine.add_keyword_rule(["test"], case_sensitive=False)
        engine.clear()
        assert engine.rule_count() == 0