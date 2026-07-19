"""Rule 测试。"""

from __future__ import annotations

import re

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


def _env(text: str = "", type_: str = "t", kind: MsgKind = MsgKind.TEXT,
         source_kind: SourceKind | None = SourceKind.DINGTALK,
         source_name: str = "bot") -> Envelope:
    src = SourceRef(kind=source_kind, name=source_name) if source_kind else None
    return Envelope(type=type_, text=text, msg_kind=kind, source=src)


class TestRegexRule:
    def test_search_match(self) -> None:
        r = RegexRule(r"^/cmd\s+(\S+)")
        m = r.matches(_env("/cmd abc"))
        assert m is not None
        assert m.group(1) == "abc"

    def test_no_match(self) -> None:
        r = RegexRule(r"^/cmd\s+(\S+)")
        assert r.matches(_env("hello")) is None


class TestKeywordRule:
    def test_match_keyword(self) -> None:
        r = KeywordRule("紧急", "故障")
        assert r.matches(_env("服务器紧急")) is not None

    def test_case_insensitive(self) -> None:
        r = KeywordRule("URGENT")
        assert r.matches(_env("urgent issue")) is not None

    def test_empty_kw(self) -> None:
        with pytest.raises(ValueError):
            KeywordRule()

    def test_all_empty(self) -> None:
        with pytest.raises(ValueError):
            KeywordRule("", "   ")


class TestMsgKindRule:
    def test_match(self) -> None:
        r = MsgKindRule(MsgKind.TEXT)
        assert r.matches(_env("hi")) is not None
        env2 = _env("x", kind=MsgKind.IMAGE)
        assert r.matches(env2) is None

    def test_multi(self) -> None:
        r = MsgKindRule(MsgKind.TEXT, MsgKind.IMAGE)
        assert r.matches(_env("x", kind=MsgKind.IMAGE)) is not None

    def test_empty(self) -> None:
        with pytest.raises(ValueError):
            MsgKindRule()


class TestSourceRule:
    def test_kind_only(self) -> None:
        r = SourceRule(kind=SourceKind.DINGTALK)
        assert r.matches(_env()) is not None
        env = _env(source_kind=SourceKind.ERP, source_name="erp_a")
        assert r.matches(env) is None

    def test_names_only(self) -> None:
        r = SourceRule(names=("order_bot", "admin_bot"))
        assert r.matches(_env(source_name="order_bot")) is not None
        env = _env(source_name="other_bot")
        assert r.matches(env) is None

    def test_kind_and_names(self) -> None:
        r = SourceRule(kind=SourceKind.DINGTALK, names=("order_bot",))
        assert r.matches(_env(source_name="order_bot")) is not None
        env = _env(source_kind=SourceKind.ERP, source_name="order_bot")
        assert r.matches(env) is None

    def test_no_source(self) -> None:
        r = SourceRule(kind=SourceKind.DINGTALK)
        env = Envelope(source=None)
        assert r.matches(env) is None


class TestTypeRule:
    def test_exact(self) -> None:
        r = TypeRule("order.query")
        assert r.matches(_env(type_="order.query")) is not None
        assert r.matches(_env(type_="order.cancel")) is None

    def test_wildcard_star(self) -> None:
        r = TypeRule("*")
        assert r.matches(_env(type_="anything")) is not None

    def test_one_segment(self) -> None:
        r = TypeRule("erp.*")
        assert r.matches(_env(type_="erp.reply")) is not None
        assert r.matches(_env(type_="erp.order.status")) is None

    def test_multi_segment(self) -> None:
        r = TypeRule("erp.**")
        assert r.matches(_env(type_="erp.reply")) is not None
        assert r.matches(_env(type_="erp.order.status")) is not None
        assert r.matches(_env(type_="order.cancel")) is None


class TestCombinators:
    def test_all_and(self) -> None:
        r = AllRule(MsgKindRule(MsgKind.TEXT), RegexRule(r"^/"))
        assert r.matches(_env("/hi")) is not None
        assert r.matches(_env("hi")) is None

    def test_any_or(self) -> None:
        r = AnyRule(KeywordRule("a"), KeywordRule("b"))
        assert r.matches(_env("a only")) is not None
        assert r.matches(_env("b only")) is not None
        assert r.matches(_env("c only")) is None

    def test_empty_combinator(self) -> None:
        with pytest.raises(ValueError):
            AllRule()
        with pytest.raises(ValueError):
            AnyRule()