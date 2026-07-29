# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""RuleEngine 高性能规则匹配基准测试.

覆盖: match_text, text_matches_any, match_batch 吞吐,
正则规则匹配性能, 随规则数增长曲线。
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]

# RuleEngine 在 corecore 中,可能未编译
_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
RuleEngine = getattr(_corecore, "RuleEngine", None)


@pytest.fixture
def engine() -> object:
    if RuleEngine is None:
        pytest.skip("RuleEngine 不可用")
    eng = RuleEngine(cache_capacity=1000)
    return eng


class TestRuleEngineKeywordBenchmark:
    @staticmethod
    def test_match_text_single_rule(benchmark, engine: object) -> None:
        engine.add_keyword_rule(["订单", "取消"], False)
        result = benchmark(engine.match_text, "我想取消订单")
        assert len(result) >= 1

    @staticmethod
    def test_match_text_many_rules(benchmark, engine: object) -> None:
        keywords = [f"keyword-{i}" for i in range(100)]
        engine.add_keyword_rule(keywords, False)
        result = benchmark(engine.match_text, "keyword-50 关键字")
        assert len(result) >= 1

    @staticmethod
    def test_text_matches_any(benchmark, engine: object) -> None:
        engine.add_keyword_rule(["hi", "hello", "hey"], False)
        benchmark(engine.text_matches_any, "hello world")


class TestRuleEngineRegexBenchmark:
    @staticmethod
    def test_match_regex_simple(benchmark, engine: object) -> None:
        engine.add_regex_rule(r"order-\d{6,}")
        benchmark(engine.match_text, "order-123456")

    @staticmethod
    def test_match_regex_no_match(benchmark, engine: object) -> None:
        engine.add_regex_rule(r"order-\d{6,}")
        benchmark(engine.match_text, "order-short")

    @staticmethod
    def test_match_regex_complex(benchmark, engine: object) -> None:
        patterns = [
            r"order-(\d{6,})",
            r"cancel-([a-z]+)-(\d+)",
            r"refund-\d{4}-\d{2}",
        ]
        for p in patterns:
            engine.add_regex_rule(p)
        benchmark(engine.match_text, "cancel-order-123")


class TestRuleEngineBatchBenchmark:
    @staticmethod
    def test_match_batch_texts(benchmark, engine: object) -> None:
        engine.add_keyword_rule(["订单", "取消", "发货"], False)
        texts = [f"文本{i}包含订单关键词" for i in range(100)]
        types = ["test"] * 100
        benchmark(engine.match_batch, texts, types)

    @staticmethod
    def test_match_batch_empty_engine(benchmark, engine: object) -> None:
        engine.clear()
        texts = ["text"] * 100
        types = ["type"] * 100
        benchmark(engine.match_batch, texts, types)


class TestRuleEngineTypeBenchmark:
    @staticmethod
    def test_match_type_rule(benchmark, engine: object) -> None:
        engine.add_type_rule("dingtalk.*")
        engine.add_type_rule("erp.**")
        benchmark(engine.match_type, "dingtalk.message")


class TestRuleEngineCacheBenchmark:
    @staticmethod
    def test_cache_hit_performance(engine: object) -> None:
        """cache_stats API 可调用."""
        engine.add_keyword_rule(["订单"], False)
        for _ in range(10):
            engine.match_text("查询订单")
        stats = engine.cache_stats()
        # cache_stats 返回字典, 验证其包含 size/capacity 键
        if isinstance(stats, dict):
            assert "size" in stats, "cache_stats 应包含 size 字段"
            assert "capacity" in stats, "cache_stats 应包含 capacity 字段"

    @staticmethod
    def test_clear_cache(benchmark, engine: object) -> None:
        engine.add_keyword_rule(["订单"], False)
        for _ in range(10):
            engine.match_text("订单查询")
        benchmark(engine.clear_cache)


__all__ = [
    "TestRuleEngineBatchBenchmark",
    "TestRuleEngineCacheBenchmark",
    "TestRuleEngineKeywordBenchmark",
    "TestRuleEngineRegexBenchmark",
    "TestRuleEngineTypeBenchmark",
]
