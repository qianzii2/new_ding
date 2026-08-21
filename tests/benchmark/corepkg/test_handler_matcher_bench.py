# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""性能基准: HandlerMatcher 匹配 + collect_intents 延迟 + apply_intents 吞吐."""
from __future__ import annotations

import pytest
from corecore import HandlerMatcher


@pytest.mark.benchmark(min_rounds=10, warmup=True)
class TestHandlerMatcherBench:
    """HandlerMatcher 匹配热路径基准."""

    def test_match_100_specs_keyword(self, benchmark):
        matcher = HandlerMatcher(cache_capacity=10000)
        for i in range(100):
            matcher.compile_spec(i, [[{"kind": "keyword", "keywords": [f"kw{i}"], "case_sensitive": False}]])
        def run():
            return matcher.match_envelope("this is kw50 test", "dingtalk.message")
        result = benchmark(run)
        assert result == [50]

    def test_match_100_specs_regex(self, benchmark):
        matcher = HandlerMatcher(cache_capacity=10000)
        for i in range(100):
            matcher.compile_spec(i, [[{"kind": "regex", "pattern": rf"pattern-{i}\d{{3}}"}]])
        def run():
            return matcher.match_envelope("pattern-50-abc", "dingtalk.message")
        result = benchmark(run)
        assert result == [50]


@pytest.mark.benchmark(min_rounds=10, warmup=True)
class TestCollectIntentsBench:
    """collect_intents 端到端延迟."""

    def test_collect_intents_no_match(self, benchmark, handler_group, peer_registry, dingtalk_envelope):
        async def run():
            return await handler_group.collect_intents(
                dingtalk_envelope, peers=peer_registry, deps={})
        result = benchmark(run)
        assert result == []

    def test_collect_intents_keyword_match(self, benchmark, handler_group, peer_registry, dingtalk_envelope):
        from corepkg.contracts.rule import KeywordRule
        from corepkg.contracts.envelope import Target
        from corepkg.runtime.handler import handler
        from corepkg.runtime.sender import Sender

        @handler(name="bench", rules=[KeywordRule("订单")], send_to=[Target(kind="bot", name="bot1")], priority=10)
        async def h(env, send):
            return []

        handler_group.add(h)
        dingtalk_envelope = dingtalk_envelope  # has text with "订单"

        async def run():
            return await handler_group.collect_intents(
                dingtalk_envelope, peers=peer_registry, deps={})
        result = benchmark(run)
        assert isinstance(result, list)