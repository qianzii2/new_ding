# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: HandlerMatcher — compile_spec + match_envelope 返回值契约。

参照 pydantic-core 模式: Python 直接 import 真实 corecore，不 mock。
"""
from __future__ import annotations

import pytest
from corecore import HandlerMatcher


class TestHandlerMatcherFFIConstruct:
    """构造与生命周期."""

    def test_construct_default(self):
        matcher = HandlerMatcher()
        assert matcher.spec_count() == 0
        assert matcher.rule_count() == 0

    def test_construct_with_capacity(self):
        matcher = HandlerMatcher(cache_capacity=5000)
        assert matcher.spec_count() == 0


class TestHandlerMatcherFFICompile:
    """compile_spec 编译规则."""

    def test_compile_keyword_spec(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(1, [[{"kind": "keyword", "keywords": ["订单", "取消"], "case_sensitive": False}]])
        assert matcher.spec_count() == 1
        assert matcher.rule_count() >= 1
        assert matcher.has_spec(1)

    def test_compile_regex_spec(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(2, [[{"kind": "regex", "pattern": r"order-\d{6,}"}]])
        assert matcher.spec_count() == 1
        assert matcher.has_spec(2)

    def test_compile_source_spec(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(3, [[{"kind": "source", "source_kinds": ["dingtalk"], "source_names": ["bot1"]}]])
        assert matcher.spec_count() == 1

    def test_compile_type_spec(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(4, [[{"kind": "type", "type_pattern": "dingtalk.*"}]])
        assert matcher.spec_count() == 1

    def test_compile_msg_kind_spec(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(5, [[{"kind": "msg_kind", "msg_kinds": ["text", "image"]}]])
        assert matcher.spec_count() == 1

    def test_compile_multiple_specs(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(10, [[{"kind": "keyword", "keywords": ["hello"], "case_sensitive": False}]])
        matcher.compile_spec(20, [[{"kind": "regex", "pattern": r"bye"}]])
        assert matcher.spec_count() == 2

    def test_compile_with_sources_constraint(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(6, [[{"kind": "keyword", "keywords": ["test"], "case_sensitive": False}]],
                             sources=["dingtalk"], source_names=["bot1"])
        assert matcher.spec_count() == 1

    def test_compile_invalid_regex_rejected(self):
        matcher = HandlerMatcher()
        with pytest.raises(ValueError):
            matcher.compile_spec(7, [[{"kind": "regex", "pattern": "["}]])


class TestHandlerMatcherFFIMatch:
    """match_envelope 匹配返回值契约."""

    def test_match_keyword_hit(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(1, [[{"kind": "keyword", "keywords": ["订单"], "case_sensitive": False}]])
        result = matcher.match_envelope("我要查询订单", "dingtalk.message")
        assert result == [1]

    def test_match_keyword_miss(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(1, [[{"kind": "keyword", "keywords": ["订单"], "case_sensitive": False}]])
        result = matcher.match_envelope("hello world", "dingtalk.message")
        assert result == []

    def test_match_regex_hit(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(2, [[{"kind": "regex", "pattern": r"order-\d{6,}"}]])
        result = matcher.match_envelope("order-123456", "dingtalk.message")
        assert result == [2]

    def test_match_with_source_filter(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(3, [[{"kind": "keyword", "keywords": ["test"], "case_sensitive": False}]],
                             sources=["dingtalk"])
        # 匹配 source_kind=dingtalk
        result = matcher.match_envelope("test", "dingtalk.message",
                                        source_kind="dingtalk", source_name="bot1")
        assert result == [3]

    def test_match_source_mismatch_blocked(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(3, [[{"kind": "keyword", "keywords": ["test"], "case_sensitive": False}]],
                             sources=["dingtalk"])
        # source_kind 不匹配
        result = matcher.match_envelope("test", "erp.message",
                                        source_kind="erp", source_name="erp1")
        assert result == []

    def test_match_with_capture(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(4, [[{"kind": "regex", "pattern": r"order-(\d{6,})"}]])
        result = matcher.match_envelope_with_capture("order-123456", "dingtalk.message")
        assert len(result) == 1
        spec_id, groups, full_match, spans = result[0]
        assert spec_id == 4
        assert "123456" in groups

    def test_match_multiple_specs(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(1, [[{"kind": "keyword", "keywords": ["订单"], "case_sensitive": False}]])
        matcher.compile_spec(2, [[{"kind": "keyword", "keywords": ["查询"], "case_sensitive": False}]])
        result = matcher.match_envelope("查询订单", "dingtalk.message")
        assert sorted(result) == [1, 2]


class TestHandlerMatcherFFIClear:
    """clear 清空所有规则."""

    def test_clear(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(1, [[{"kind": "keyword", "keywords": ["test"], "case_sensitive": False}]])
        assert matcher.spec_count() == 1
        matcher.clear()
        assert matcher.spec_count() == 0
        assert matcher.rule_count() == 0


class TestHandlerMatcherFFIListSpecIds:
    """list_spec_ids 返回所有已注册 spec_id."""

    def test_list_spec_ids(self):
        matcher = HandlerMatcher()
        matcher.compile_spec(10, [[{"kind": "keyword", "keywords": ["a"], "case_sensitive": False}]])
        matcher.compile_spec(20, [[{"kind": "keyword", "keywords": ["b"], "case_sensitive": False}]])
        ids = matcher.list_spec_ids()
        assert sorted(ids) == [10, 20]