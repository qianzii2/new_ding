# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Rule 测试."""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.rule import (
    AllRule,
    AnyRule,
    KeywordRule,
    MsgKindRule,
    RegexRule,
    SourceRule,
    TypeRule,
)
from tests.unit.corepkg.asserts import expect_equal, expect_none, expect_not_none


def _env(
    text: str = "",
    type_: str = "t",
    kind: MsgKind = MsgKind.TEXT,
    source_kind: SourceKind | None = SourceKind.DINGTALK,
    source_name: str = "bot",
) -> Envelope:
    src = SourceRef(kind=source_kind, name=source_name) if source_kind else None
    return Envelope(type=type_, text=text, msg_kind=kind, source=src)


class _TestRegexRule:
    @staticmethod
    def test_search_match() -> None:
        r = RegexRule(r"^/cmd\s+(\S+)")
        m = r.matches(_env("/cmd abc"))
        expect_not_none(m, "正则规则应匹配命令文本")
        expect_equal(m.group(1), "abc", 'm.group(1) == "abc"')

    @staticmethod
    def test_no_match() -> None:
        r = RegexRule(r"^/cmd\s+(\S+)")
        expect_none(r.matches(_env("hello")), 'r.matches(_env("hello")) is None')


class _TestKeywordRule:
    @staticmethod
    def test_match_keyword() -> None:
        r = KeywordRule("紧急", "故障")
        expect_not_none(r.matches(_env("服务器紧急")), "应匹配紧急关键字")

    @staticmethod
    def test_case_insensitive() -> None:
        r = KeywordRule("URGENT")
        expect_not_none(r.matches(_env("urgent issue")), "关键字匹配应忽略大小写")

    @staticmethod
    def test_empty_kw() -> None:
        with pytest.raises(ValueError, match="KeywordRule"):
            KeywordRule()

    @staticmethod
    def test_all_empty() -> None:
        with pytest.raises(ValueError, match="KeywordRule"):
            KeywordRule("", "   ")


class _TestMsgKindRule:
    @staticmethod
    def test_match() -> None:
        r = MsgKindRule(MsgKind.TEXT)
        expect_not_none(r.matches(_env("hi")), "应匹配文本消息")
        env2 = _env("x", kind=MsgKind.IMAGE)
        expect_none(r.matches(env2), "r.matches(env2) is None")

    @staticmethod
    def test_multi() -> None:
        r = MsgKindRule(MsgKind.TEXT, MsgKind.IMAGE)
        expect_not_none(r.matches(_env("x", kind=MsgKind.IMAGE)), "应匹配图片消息")

    @staticmethod
    def test_empty() -> None:
        with pytest.raises(ValueError, match="MsgKindRule"):
            MsgKindRule()


class _TestSourceRule:
    @staticmethod
    def test_kind_only() -> None:
        r = SourceRule(kind=SourceKind.DINGTALK)
        expect_not_none(r.matches(_env()), "应匹配钉钉来源")
        env = _env(source_kind=SourceKind.ERP, source_name="erp_a")
        expect_none(r.matches(env), "r.matches(env) is None")

    @staticmethod
    def test_names_only() -> None:
        r = SourceRule(names=("order_bot", "admin_bot"))
        expect_not_none(r.matches(_env(source_name="order_bot")), "应匹配指定来源名称")
        env = _env(source_name="other_bot")
        expect_none(r.matches(env), "r.matches(env) is None")

    @staticmethod
    def test_kind_and_names() -> None:
        r = SourceRule(kind=SourceKind.DINGTALK, names=("order_bot",))
        expect_not_none(r.matches(_env(source_name="order_bot")), "应匹配指定来源名称")
        env = _env(source_kind=SourceKind.ERP, source_name="order_bot")
        expect_none(r.matches(env), "r.matches(env) is None")

    @staticmethod
    def test_no_source() -> None:
        r = SourceRule(kind=SourceKind.DINGTALK)
        env = Envelope(source=None)
        expect_none(r.matches(env), "r.matches(env) is None")


class _TestTypeRule:
    @staticmethod
    def test_exact() -> None:
        r = TypeRule("order.query")
        expect_not_none(r.matches(_env(type_="order.query")), "应精确匹配消息类型")
        expect_none(
            r.matches(_env(type_="order.cancel")), 'r.matches(_env(type_="order.cancel")) is None'
        )

    @staticmethod
    def test_wildcard_star() -> None:
        r = TypeRule("*")
        expect_not_none(r.matches(_env(type_="anything")), "星号应匹配任意类型")

    @staticmethod
    def test_one_segment() -> None:
        r = TypeRule("erp.*")
        expect_not_none(r.matches(_env(type_="erp.reply")), "应匹配 ERP 子类型")
        expect_none(
            r.matches(_env(type_="erp.order.status")),
            'r.matches(_env(type_="erp.order.status")) is None',
        )

    @staticmethod
    def test_multi_segment() -> None:
        r = TypeRule("erp.**")
        expect_not_none(r.matches(_env(type_="erp.reply")), "应匹配 ERP 子类型")
        expect_not_none(r.matches(_env(type_="erp.order.status")), "双星号应匹配多段类型")
        expect_none(
            r.matches(_env(type_="order.cancel")), 'r.matches(_env(type_="order.cancel")) is None'
        )


class _TestCombinators:
    @staticmethod
    def test_all_and() -> None:
        r = AllRule(MsgKindRule(MsgKind.TEXT), RegexRule(r"^/"))
        expect_not_none(r.matches(_env("/hi")), "组合规则应同时匹配")
        expect_none(r.matches(_env("hi")), 'r.matches(_env("hi")) is None')

    @staticmethod
    def test_any_or() -> None:
        r = AnyRule(KeywordRule("a"), KeywordRule("b"))
        expect_not_none(r.matches(_env("a only")), "任一规则匹配时应成功")
        expect_not_none(r.matches(_env("b only")), "第二条规则匹配时应成功")
        expect_none(r.matches(_env("c only")), 'r.matches(_env("c only")) is None')

    @staticmethod
    def test_empty_combinator() -> None:
        with pytest.raises(ValueError, match="AllRule"):
            AllRule()
        with pytest.raises(ValueError, match="AnyRule"):
            AnyRule()


TestCombinators = _TestCombinators
TestKeywordRule = _TestKeywordRule
TestMsgKindRule = _TestMsgKindRule
TestRegexRule = _TestRegexRule
TestSourceRule = _TestSourceRule
TestTypeRule = _TestTypeRule
