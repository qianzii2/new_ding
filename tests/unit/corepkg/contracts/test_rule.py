# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Rule 契约测试: 6种规则匹配、组合规则、边界值、暗场景.

测试场景:
- 正常: 每种规则匹配/不匹配
- 边界: 空文本、空关键词、空 source
- 错误: 无效正则、无关键词、无子规则
- 组合: AllRule AND、AnyRule OR
- 暗场景: match 为 None 时的处理
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.rule import (
    AllRule,
    AnyRule,
    KeywordRule,
    MsgKindRule,
    RegexRule,
    Rule,
    SourceRule,
    TypeRule,
)


class TestKeywordRule:
    """KeywordRule: 关键词匹配."""

    @staticmethod
    def test_matches_single_keyword() -> None:
        """单个关键词命中."""
        env = Envelope(text="我要查询订单")
        rule = KeywordRule("订单")
        assert rule.matches(env) is not None

    @staticmethod
    def test_no_match_when_keyword_absent() -> None:
        """关键词不存在时返回 None."""
        env = Envelope(text="hello world")
        rule = KeywordRule("订单")
        assert rule.matches(env) is None

    @staticmethod
    def test_case_insensitive_by_default() -> None:
        """默认不区分大小写."""
        env = Envelope(text="HELLO")
        rule = KeywordRule("hello")
        assert rule.matches(env) is not None

    @staticmethod
    def test_case_sensitive_mode() -> None:
        """case_sensitive=True 时区分大小写."""
        env = Envelope(text="HELLO")
        rule = KeywordRule("hello", case_sensitive=True)
        assert rule.matches(env) is None

    @staticmethod
    def test_matches_any_of_multiple_keywords() -> None:
        """多个关键词中任一命中即命中."""
        env = Envelope(text="取消订单")
        rule = KeywordRule("查询", "取消", "退款")
        assert rule.matches(env) is not None

    @staticmethod
    def test_empty_keywords_raises() -> None:
        """空关键词列表应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要一个非空关键词"):
            KeywordRule()

    @staticmethod
    def test_whitespace_only_keywords_raises() -> None:
        """全是空白的关键词应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要一个非空关键词"):
            KeywordRule("   ", "\t")

    @staticmethod
    def test_empty_text_returns_none() -> None:
        """空文本匹配关键词返回 None."""
        env = Envelope(text="")
        rule = KeywordRule("订单")
        assert rule.matches(env) is None

    @staticmethod
    def test_keyword_in_middle_of_text() -> None:
        """关键词在文本中间时也能命中."""
        env = Envelope(text="这是一个订单查询系统")
        rule = KeywordRule("订单")
        assert rule.matches(env) is not None


class TestRegexRule:
    """RegexRule: 正则匹配."""

    @staticmethod
    def test_matches_pattern() -> None:
        """正则匹配命中."""
        env = Envelope(text="order-123456")
        rule = RegexRule(r"order-\d{6,}")
        assert rule.matches(env) is not None

    @staticmethod
    def test_no_match_when_pattern_absent() -> None:
        """正则不匹配时返回 None."""
        env = Envelope(text="hello")
        rule = RegexRule(r"order-\d{6,}")
        assert rule.matches(env) is None

    @staticmethod
    def test_capture_groups() -> None:
        """正则捕获组可用."""
        env = Envelope(text="order-123456")
        rule = RegexRule(r"order-(\d{6,})")
        m = rule.matches(env)
        assert m is not None
        assert m.group(1) == "123456"

    @staticmethod
    def test_multiple_capture_groups() -> None:
        """多个捕获组."""
        env = Envelope(text="/换班 张三 李四")
        rule = RegexRule(r"^/换班\s+(\S+)\s+(\S+)\s*$")
        m = rule.matches(env)
        assert m is not None
        assert m.group(1) == "张三"
        assert m.group(2) == "李四"

    @staticmethod
    def test_empty_text_returns_none() -> None:
        """空文本匹配正则返回 None."""
        env = Envelope(text="")
        rule = RegexRule(r"order-\d{6,}")
        assert rule.matches(env) is None

    @staticmethod
    def test_search_not_fullmatch() -> None:
        """RegexRule 使用 search 而非 fullmatch, 可以部分匹配."""
        env = Envelope(text="请帮我查询 order-123456 的状态")
        rule = RegexRule(r"order-\d{6,}")
        assert rule.matches(env) is not None

    @staticmethod
    def test_case_insensitive_with_flag() -> None:
        """RegexRule 通过 flags 支持大小写不敏感."""
        import re
        env = Envelope(text="ORDER-123456")
        rule = RegexRule(r"order-\d{6,}", flags=re.IGNORECASE)
        assert rule.matches(env) is not None


class TestSourceRule:
    """SourceRule: 按 source.kind/name 过滤."""

    @staticmethod
    def test_matches_kind() -> None:
        """按 source.kind 匹配."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"))
        rule = SourceRule(kind=SourceKind.DINGTALK)
        assert rule.matches(env) is not None

    @staticmethod
    def test_no_match_wrong_kind() -> None:
        """source.kind 不匹配时返回 None."""
        env = Envelope(source=SourceRef(kind=SourceKind.ERP, name="erp1"))
        rule = SourceRule(kind=SourceKind.DINGTALK)
        assert rule.matches(env) is None

    @staticmethod
    def test_matches_name() -> None:
        """按 source.name 匹配."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"))
        rule = SourceRule(names=["bot1", "bot2"])
        assert rule.matches(env) is not None

    @staticmethod
    def test_no_match_wrong_name() -> None:
        """source.name 不在列表中时返回 None."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot3"))
        rule = SourceRule(names=["bot1", "bot2"])
        assert rule.matches(env) is None

    @staticmethod
    def test_no_source_returns_none() -> None:
        """env.source 为 None 时返回 None."""
        env = Envelope(source=None)
        rule = SourceRule(kind=SourceKind.DINGTALK)
        assert rule.matches(env) is None

    @staticmethod
    def test_both_kind_and_name() -> None:
        """同时指定 kind 和 name, 两者都满足才命中."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"))
        rule = SourceRule(kind=SourceKind.DINGTALK, names=["bot1"])
        assert rule.matches(env) is not None

    @staticmethod
    def test_kind_match_but_name_mismatch() -> None:
        """kind 匹配但 name 不匹配, 返回 None."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot3"))
        rule = SourceRule(kind=SourceKind.DINGTALK, names=["bot1"])
        assert rule.matches(env) is None

    @staticmethod
    def test_no_kind_no_name_matches_always() -> None:
        """未设 kind 和 name 时永远命中."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"))
        rule = SourceRule()
        assert rule.matches(env) is not None


class TestMsgKindRule:
    """MsgKindRule: 按消息类型过滤."""

    @staticmethod
    def test_matches_single_kind() -> None:
        """单个 MsgKind 匹配."""
        env = Envelope(msg_kind=MsgKind.TEXT)
        rule = MsgKindRule(MsgKind.TEXT)
        assert rule.matches(env) is not None

    @staticmethod
    def test_no_match_wrong_kind() -> None:
        """MsgKind 不匹配返回 None."""
        env = Envelope(msg_kind=MsgKind.TEXT)
        rule = MsgKindRule(MsgKind.IMAGE)
        assert rule.matches(env) is None

    @staticmethod
    def test_matches_any_of_multiple() -> None:
        """多个 MsgKind 中任一匹配即命中."""
        env = Envelope(msg_kind=MsgKind.IMAGE)
        rule = MsgKindRule(MsgKind.TEXT, MsgKind.IMAGE, MsgKind.FILE)
        assert rule.matches(env) is not None

    @staticmethod
    def test_empty_kinds_raises() -> None:
        """空 MsgKind 列表应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要一个 MsgKind"):
            MsgKindRule()


class TestTypeRule:
    """TypeRule: 按 type 字符串 pattern 匹配."""

    @staticmethod
    def test_exact_match() -> None:
        """精确匹配."""
        env = Envelope(type="dingtalk.message")
        rule = TypeRule("dingtalk.message")
        assert rule.matches(env) is not None

    @staticmethod
    def test_star_matches_single_segment() -> None:
        """dingtalk.* 匹配单段."""
        env = Envelope(type="dingtalk.message")
        rule = TypeRule("dingtalk.*")
        assert rule.matches(env) is not None

    @staticmethod
    def test_star_does_not_match_multiple_segments() -> None:
        """dingtalk.* 不匹配多段."""
        env = Envelope(type="dingtalk.message.card")
        rule = TypeRule("dingtalk.*")
        assert rule.matches(env) is None

    @staticmethod
    def test_double_star_matches_multiple_segments() -> None:
        """erp.** 匹配多段."""
        env = Envelope(type="erp.order.cancel")
        rule = TypeRule("erp.**")
        assert rule.matches(env) is not None

    @staticmethod
    def test_wildcard_matches_everything() -> None:
        """* 匹配所有 type."""
        env = Envelope(type="anything.here")
        rule = TypeRule("*")
        assert rule.matches(env) is not None

    @staticmethod
    def test_empty_type() -> None:
        """空 type 字符串."""
        env = Envelope(type="")
        rule = TypeRule("dingtalk.*")
        assert rule.matches(env) is None


class TestAllRule:
    """AllRule: AND 组合."""

    @staticmethod
    def test_all_match() -> None:
        """所有子规则命中时命中."""
        env = Envelope(
            text="查询订单",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        rule = AllRule(
            KeywordRule("订单"),
            SourceRule(kind=SourceKind.DINGTALK),
        )
        assert rule.matches(env) is not None

    @staticmethod
    def test_one_fails_all_fails() -> None:
        """任一子规则不命中则整体不命中."""
        env = Envelope(
            text="hello",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        rule = AllRule(
            KeywordRule("订单"),
            SourceRule(kind=SourceKind.DINGTALK),
        )
        assert rule.matches(env) is None

    @staticmethod
    def test_empty_rules_raises() -> None:
        """空子规则列表应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要一条子规则"):
            AllRule()

    @staticmethod
    def test_nested_all_rule() -> None:
        """嵌套 AllRule."""
        env = Envelope(
            text="查询订单",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
        )
        rule = AllRule(
            AllRule(KeywordRule("订单"), SourceRule(kind=SourceKind.DINGTALK)),
            MsgKindRule(MsgKind.TEXT),
        )
        assert rule.matches(env) is not None


class TestAnyRule:
    """AnyRule: OR 组合."""

    @staticmethod
    def test_any_match() -> None:
        """任一子规则命中即命中."""
        env = Envelope(text="hello")
        rule = AnyRule(
            KeywordRule("订单"),
            KeywordRule("hello"),
        )
        assert rule.matches(env) is not None

    @staticmethod
    def test_all_fail() -> None:
        """所有子规则都不命中则返回 None."""
        env = Envelope(text="world")
        rule = AnyRule(
            KeywordRule("订单"),
            KeywordRule("hello"),
        )
        assert rule.matches(env) is None

    @staticmethod
    def test_empty_rules_raises() -> None:
        """空子规则列表应抛出 ValueError."""
        with pytest.raises(ValueError, match="至少需要一条子规则"):
            AnyRule()

    @staticmethod
    def test_returns_first_match() -> None:
        """AnyRule 返回第一个命中的子规则的 match."""
        env = Envelope(text="order-123456")
        rule = AnyRule(
            KeywordRule("order"),
            RegexRule(r"order-(\d{6,})"),
        )
        m = rule.matches(env)
        assert m is not None
        # 第一个 KeywordRule 命中, 返回其 match
        # RegexRule 不会被评估

    @staticmethod
    def test_any_rule_with_source_and_keyword() -> None:
        """AnyRule 组合 SourceRule 和 KeywordRule."""
        env = Envelope(
            text="hello",
            source=SourceRef(kind=SourceKind.ERP, name="erp1"),
        )
        rule = AnyRule(
            SourceRule(kind=SourceKind.DINGTALK),
            KeywordRule("hello"),
        )
        # SourceRule 不命中, 但 KeywordRule 命中
        assert rule.matches(env) is not None


class TestRuleDarkScenarios:
    """Rule 暗场景: 边界值和错误路径."""

    @staticmethod
    def test_env_text_is_none_like() -> None:
        """env.text 为空字符串时, 关键词匹配应返回 None."""
        env = Envelope(text="")
        rule = KeywordRule("订单")
        assert rule.matches(env) is None

    @staticmethod
    def test_source_rule_with_no_kind_no_names() -> None:
        """SourceRule 无 kind 无 names 时, 只要有 source 就命中."""
        env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="any"))
        rule = SourceRule()
        assert rule.matches(env) is not None

    @staticmethod
    def test_all_rule_with_nested_any() -> None:
        """AllRule 内嵌 AnyRule 的组合."""
        env = Envelope(
            text="查询订单",
            source=SourceRef(kind=SourceKind.ERP, name="erp-sys"),
        )
        rule = AllRule(
            KeywordRule("订单"),
            AnyRule(
                SourceRule(kind=SourceKind.DINGTALK),
                SourceRule(kind=SourceKind.ERP),
            ),
        )
        # KeywordRule 命中 + AnyRule 中 SourceRule(ERP) 命中
        assert rule.matches(env) is not None

    @staticmethod
    def test_rule_polymorphism() -> None:
        """所有 Rule 子类都是 Rule 的实例."""
        assert isinstance(KeywordRule("订单"), Rule)
        assert isinstance(RegexRule(r"order"), Rule)
        assert isinstance(SourceRule(), Rule)
        assert isinstance(MsgKindRule(MsgKind.TEXT), Rule)
        assert isinstance(TypeRule("*"), Rule)
        assert isinstance(AllRule(KeywordRule("x")), Rule)
        assert isinstance(AnyRule(KeywordRule("x")), Rule)