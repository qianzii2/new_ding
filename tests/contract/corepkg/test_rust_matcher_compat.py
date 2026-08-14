# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""P0-A 兼容测试: Rust HandlerMatcher 与 Python HandlerGroup 匹配结果对比.

验证在相同 HandlerSpec + Envelope 输入下, Rust Matcher 和 Python
HandlerGroup._match_spec 返回的命中集合完全一致.
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.rule import (
    AllRule,
    AnyRule,
    KeywordRule,
    MsgKindRule,
    RegexRule,
    SourceRule,
    TypeRule,
)


# ----- Python-side rule matching (ground truth) -----


def _python_match(spec: dict[str, Any], env: Envelope) -> bool:
    """纯 Python 规则匹配, 作为 ground truth."""
    # source filter
    if env.source is not None:
        if spec.get("sources") and env.source.kind not in spec["sources"]:
            return False
        if spec.get("source_names") and env.source.name not in spec["source_names"]:
            return False

    for rule in spec["rules"]:
        kind = rule["kind"]
        if kind == "keyword":
            text = env.text or ""
            kws = rule["keywords"]
            case = rule.get("case_sensitive", False)
            matched = any(
                (kw in text) if not case else kw in text
                for kw in kws
            )
            if not matched:
                return False
        elif kind == "regex":
            pattern = rule["pattern"]
            if not re.search(pattern, env.text or ""):
                return False
        elif kind == "type":
            pat = rule["type_pattern"]
            if pat == "*":
                pass
            elif pat.endswith(".**"):
                prefix = pat[:-3]
                t = env.type or ""
                if not (t == prefix or t.startswith(prefix + ".")):
                    return False
            elif pat.endswith(".*"):
                prefix = pat[:-2]
                t = env.type or ""
                parts = t.split(".", 1)
                if parts[0] != prefix or "." in parts[1]:
                    return False
            else:
                if (env.type or "") != pat:
                    return False
        elif kind == "msg_kind":
            kinds = rule["msg_kinds"]
            if env.msg_kind not in kinds:
                return False
        elif kind == "source":
            sk = rule.get("source_kind")
            sn = rule.get("source_names")
            if sk and (env.source is None or env.source.kind != sk):
                return False
            if sn and (env.source is None or env.source.name not in sn):
                return False
    return True


def _build_python_spec(rules: list[dict[str, Any]], sources=None, source_names=None) -> dict[str, Any]:
    return {
        "rules": rules,
        "sources": sources,
        "source_names": source_names,
    }


# ----- Fixtures -----


@pytest.fixture
def rust_matcher():
    """懒加载 corecore.HandlerMatcher (corecore 未编译时跳过测试)."""
    pytest.importorskip("corecore")
    from corecore import HandlerMatcher
    return HandlerMatcher()


def _make_env(
    text: str = "",
    type_: str = "",
    msg_kind: str = "text",
    source_kind: str | None = "dingtalk",
    source_name: str | None = "bot1",
) -> Envelope:
    source = None
    if source_kind is not None:
        source = SourceRef(kind=SourceKind(source_kind), name=source_name or "default")
    return Envelope(
        id="e1",
        type=type_,
        source=source,
        msg_kind=msg_kind,
        text=text,
    )


def _compile_spec(matcher, spec_id, spec_dict):
    """把 Python spec dict 编译到 Rust Matcher (单 AND 组)."""
    rule_groups = [[r for r in spec_dict["rules"]]]
    matcher.compile_spec(
        spec_id,
        rule_groups,
        sources=spec_dict.get("sources"),
        source_names=spec_dict.get("source_names"),
    )


# ----- Test Cases -----


def test_keyword_matching(rust_matcher):
    """关键词规则: 命中/不命中."""
    spec = _build_python_spec([
        {"kind": "keyword", "keywords": ["hello", "hi"], "case_sensitive": False},
    ])
    _compile_spec(rust_matcher, 1, spec)

    env_hit = _make_env(text="say hello world")
    env_miss = _make_env(text="goodbye world")

    rust_hits = rust_matcher.match_envelope(
        env_hit.text or "", env_hit.type or "",
        msg_kind=env_hit.msg_kind,
        source_kind=env_hit.source.kind if env_hit.source else None,
        source_name=env_hit.source.name if env_hit.source else None,
    )
    assert 1 in rust_hits

    rust_miss = rust_matcher.match_envelope(
        env_miss.text or "", env_miss.type or "",
        msg_kind=env_miss.msg_kind,
        source_kind=env_miss.source.kind if env_miss.source else None,
        source_name=env_miss.source.name if env_miss.source else None,
    )
    assert 1 not in rust_miss


def test_keyword_case_sensitive(rust_matcher):
    """关键词区分大小写."""
    spec = _build_python_spec([
        {"kind": "keyword", "keywords": ["Hello"], "case_sensitive": True},
    ])
    _compile_spec(rust_matcher, 2, spec)

    env_lower = _make_env(text="say hello world")
    env_upper = _make_env(text="say Hello world")

    hits_lower = rust_matcher.match_envelope(
        env_lower.text or "", env_lower.type or "",
        msg_kind=env_lower.msg_kind,
        source_kind=env_lower.source.kind if env_lower.source else None,
        source_name=env_lower.source.name if env_lower.source else None,
    )
    assert 2 not in hits_lower

    hits_upper = rust_matcher.match_envelope(
        env_upper.text or "", env_upper.type or "",
        msg_kind=env_upper.msg_kind,
        source_kind=env_upper.source.kind if env_upper.source else None,
        source_name=env_upper.source.name if env_upper.source else None,
    )
    assert 2 in hits_upper


def test_regex_matching(rust_matcher):
    """正则规则."""
    spec = _build_python_spec([
        {"kind": "regex", "pattern": r"order.*#(\d+)"},
    ])
    _compile_spec(rust_matcher, 3, spec)

    env_hit = _make_env(text="I want to create order #12345")
    hits = rust_matcher.match_envelope(
        env_hit.text or "", env_hit.type or "",
        msg_kind=env_hit.msg_kind,
        source_kind=env_hit.source.kind if env_hit.source else None,
        source_name=env_hit.source.name if env_hit.source else None,
    )
    assert 3 in hits


def test_regex_with_capture(rust_matcher):
    """正则规则 + capture groups."""
    spec = _build_python_spec([
        {"kind": "regex", "pattern": r"order.*#(\d+)"},
    ])
    _compile_spec(rust_matcher, 4, spec)

    env = _make_env(text="order #98765 created")
    hits = rust_matcher.match_envelope_with_capture(
        env.text or "", env.type or "",
        msg_kind=env.msg_kind,
        source_kind=env.source.kind if env.source else None,
        source_name=env.source.name if env.source else None,
    )
    matched_ids = [sid for sid, _groups, _full, _spans in hits]
    assert 4 in matched_ids
    groups, full_match, spans = next(
        (g, fm, sp) for sid, g, fm, sp in hits if sid == 4
    )
    assert "98765" in groups
    assert full_match == "order #98765"
    assert spans[1] == (7, 12)  # "98765" 的字符偏移


def test_type_pattern_star(rust_matcher):
    """type pattern '*' 永远命中."""
    spec = _build_python_spec([
        {"kind": "type", "type_pattern": "*"},
    ])
    _compile_spec(rust_matcher, 5, spec)

    env = _make_env(type_="anything.here")
    hits = rust_matcher.match_envelope(
        env.text or "", env.type or "",
        msg_kind=env.msg_kind,
        source_kind=env.source.kind if env.source else None,
        source_name=env.source.name if env.source else None,
    )
    assert 5 in hits


def test_type_pattern_prefix(rust_matcher):
    """type pattern 'order.*' 前缀匹配."""
    spec = _build_python_spec([
        {"kind": "type", "type_pattern": "order.*"},
    ])
    _compile_spec(rust_matcher, 6, spec)

    env_hit = _make_env(type_="order.created")
    env_miss = _make_env(type_="user.login")

    hits = rust_matcher.match_envelope(
        env_hit.text or "", env_hit.type or "",
        msg_kind=env_hit.msg_kind,
        source_kind=env_hit.source.kind if env_hit.source else None,
        source_name=env_hit.source.name if env_hit.source else None,
    )
    assert 6 in hits

    misses = rust_matcher.match_envelope(
        env_miss.text or "", env_miss.type or "",
        msg_kind=env_miss.msg_kind,
        source_kind=env_miss.source.kind if env_miss.source else None,
        source_name=env_miss.source.name if env_miss.source else None,
    )
    assert 6 not in misses


def test_msg_kind_rule(rust_matcher):
    """msg_kind 过滤."""
    spec = _build_python_spec([
        {"kind": "msg_kind", "msg_kinds": ["text", "markdown"]},
    ])
    _compile_spec(rust_matcher, 7, spec)

    env_hit = _make_env(msg_kind="markdown")
    env_miss = _make_env(msg_kind="image")

    hits = rust_matcher.match_envelope(
        env_hit.text or "", env_hit.type or "",
        msg_kind=env_hit.msg_kind,
        source_kind=env_hit.source.kind if env_hit.source else None,
        source_name=env_hit.source.name if env_hit.source else None,
    )
    assert 7 in hits

    misses = rust_matcher.match_envelope(
        env_miss.text or "", env_miss.type or "",
        msg_kind=env_miss.msg_kind,
        source_kind=env_miss.source.kind if env_miss.source else None,
        source_name=env_miss.source.name if env_miss.source else None,
    )
    assert 7 not in misses


def test_source_filter(rust_matcher):
    """source 过滤."""
    spec = _build_python_spec(
        [],
        sources=["dingtalk"],
        source_names=["bot1"],
    )
    _compile_spec(rust_matcher, 8, spec)

    env_hit = _make_env(source_kind="dingtalk", source_name="bot1")
    env_miss_kind = _make_env(source_kind="erp", source_name="bot1")
    env_miss_name = _make_env(source_kind="dingtalk", source_name="other")

    hits = rust_matcher.match_envelope(
        env_hit.text or "", env_hit.type or "",
        msg_kind=env_hit.msg_kind,
        source_kind=env_hit.source.kind if env_hit.source else None,
        source_name=env_hit.source.name if env_hit.source else None,
    )
    assert 8 in hits

    misses_kind = rust_matcher.match_envelope(
        env_miss_kind.text or "", env_miss_kind.type or "",
        msg_kind=env_miss_kind.msg_kind,
        source_kind=env_miss_kind.source.kind if env_miss_kind.source else None,
        source_name=env_miss_kind.source.name if env_miss_kind.source else None,
    )
    assert 8 not in misses_kind

    misses_name = rust_matcher.match_envelope(
        env_miss_name.text or "", env_miss_name.type or "",
        msg_kind=env_miss_name.msg_kind,
        source_kind=env_miss_name.source.kind if env_miss_name.source else None,
        source_name=env_miss_name.source.name if env_miss_name.source else None,
    )
    assert 8 not in misses_name


def test_multiple_specs(rust_matcher):
    """多个 spec 同时编译, 验证互不干扰."""
    spec1 = _build_python_spec([
        {"kind": "keyword", "keywords": ["foo"], "case_sensitive": False},
    ])
    spec2 = _build_python_spec([
        {"kind": "type", "type_pattern": "order.*"},
    ])
    _compile_spec(rust_matcher, 10, spec1)
    _compile_spec(rust_matcher, 20, spec2)

    env_both = _make_env(text="foo", type_="order.created")
    hits = rust_matcher.match_envelope(
        env_both.text or "", env_both.type or "",
        msg_kind=env_both.msg_kind,
        source_kind=env_both.source.kind if env_both.source else None,
        source_name=env_both.source.name if env_both.source else None,
    )
    assert 10 in hits
    assert 20 in hits

    env_only_kw = _make_env(text="foo", type_="user.login")
    hits2 = rust_matcher.match_envelope(
        env_only_kw.text or "", env_only_kw.type or "",
        msg_kind=env_only_kw.msg_kind,
        source_kind=env_only_kw.source.kind if env_only_kw.source else None,
        source_name=env_only_kw.source.name if env_only_kw.source else None,
    )
    assert 10 in hits2
    assert 20 not in hits2


def test_and_composition(rust_matcher):
    """AND 组合: 关键词 AND type 必须同时满足."""
    spec = _build_python_spec([
        {"kind": "keyword", "keywords": ["urgent"], "case_sensitive": False},
        {"kind": "type", "type_pattern": "order.*"},
    ])
    _compile_spec(rust_matcher, 30, spec)

    env_hit = _make_env(text="urgent: order #123", type_="order.updated")
    env_miss_kw = _make_env(text="normal order", type_="order.created")
    env_miss_type = _make_env(text="urgent: billing", type_="billing.paid")

    hits = rust_matcher.match_envelope(
        env_hit.text or "", env_hit.type or "",
        msg_kind=env_hit.msg_kind,
        source_kind=env_hit.source.kind if env_hit.source else None,
        source_name=env_hit.source.name if env_hit.source else None,
    )
    assert 30 in hits

    misses_kw = rust_matcher.match_envelope(
        env_miss_kw.text or "", env_miss_kw.type or "",
        msg_kind=env_miss_kw.msg_kind,
        source_kind=env_miss_kw.source.kind if env_miss_kw.source else None,
        source_name=env_miss_kw.source.name if env_miss_kw.source else None,
    )
    assert 30 not in misses_kw

    misses_type = rust_matcher.match_envelope(
        env_miss_type.text or "", env_miss_type.type or "",
        msg_kind=env_miss_type.msg_kind,
        source_kind=env_miss_type.source.kind if env_miss_type.source else None,
        source_name=env_miss_type.source.name if env_miss_type.source else None,
    )
    assert 30 not in misses_type


def test_msg_kind_none_excluded(rust_matcher):
    """env.msg_kind=None 时, 含 msg_kind rule 的 spec 必须不命中 (与 Python 行为一致)."""
    spec = _build_python_spec([
        {"kind": "msg_kind", "msg_kinds": ["text"]},
    ])
    _compile_spec(rust_matcher, 40, spec)

    # Python side: when env.msg_kind is None and spec has msg_kind rule -> False
    env = _make_env(msg_kind="text")

    hits = rust_matcher.match_envelope(
        env.text or "", env.type or "",
        msg_kind=None,  # explicit None
        source_kind=env.source.kind if env.source else None,
        source_name=env.source.name if env.source else None,
    )
    # Spec with msg_kind rule: when msg_kind=None, should NOT match
    assert 40 not in hits


def test_clear(rust_matcher):
    """clear() 后 matcher 为空."""
    spec = _build_python_spec([
        {"kind": "keyword", "keywords": ["test"], "case_sensitive": False},
    ])
    _compile_spec(rust_matcher, 99, spec)
    assert rust_matcher.has_spec(99)
    assert rust_matcher.spec_count() == 1

    rust_matcher.clear()
    assert not rust_matcher.has_spec(99)
    assert rust_matcher.spec_count() == 0


def test_spec_count_and_rule_count(rust_matcher):
    """spec_count / rule_count 健康检查."""
    rust_matcher.clear()
    assert rust_matcher.spec_count() == 0
    assert rust_matcher.rule_count() == 0

    spec = _build_python_spec([
        {"kind": "keyword", "keywords": ["a", "b"], "case_sensitive": False},
        {"kind": "type", "type_pattern": "order.*"},
    ])
    _compile_spec(rust_matcher, 50, spec)

    assert rust_matcher.spec_count() == 1
    assert rust_matcher.rule_count() >= 2  # keyword + type


# ----- Random Fuzz Test -----


import random


def test_fuzz_random_specs_and_envelopes(rust_matcher, seed=42):
    """随机生成 100 个 (spec, env) 对, 对比 Rust 与 Python ground truth."""
    rng = random.Random(seed)
    rust_matcher.clear()

    specs = []
    for i in range(10):
        rules = []
        # keyword rule
        if rng.random() < 0.7:
            rules.append({
                "kind": "keyword",
                "keywords": rng.sample(["hello", "order", "urgent", "cancel", "confirm"], k=rng.randint(1, 3)),
                "case_sensitive": rng.random() < 0.2,
            })
        # type rule
        if rng.random() < 0.7:
            pattern = rng.choice(["*", "order.*", "order.created", "user.*", "billing.paid"])
            rules.append({"kind": "type", "type_pattern": pattern})
        # msg_kind rule
        if rng.random() < 0.3:
            rules.append({
                "kind": "msg_kind",
                "msg_kinds": rng.sample(["text", "markdown", "image", "file"], k=rng.randint(1, 2)),
            })
        # source filter
        sources = None
        source_names = None
        if rng.random() < 0.3:
            sources = rng.sample(["dingtalk", "erp", "crawler"], k=1)
        if rng.random() < 0.3:
            source_names = rng.sample(["bot1", "bot2", "erp_sys"], k=1)

        spec_id = i + 100
        _compile_spec(rust_matcher, spec_id, {
            "rules": rules,
            "sources": sources,
            "source_names": source_names,
        })
        specs.append({
            "id": spec_id,
            "rules": rules,
            "sources": sources,
            "source_names": source_names,
        })

    msg_kinds = ["text", "markdown", "image", "file", None]
    type_values = ["order.created", "order.updated", "user.login", "billing.paid", "unknown"]

    mismatches = []
    for trial in range(200):
        text = rng.choice(["hello world", "urgent order", "cancel #123", "confirm", "random text", ""])
        type_val = rng.choice(type_values)
        msg_kind = rng.choice(msg_kinds)
        source_kind = rng.choice(["dingtalk", "erp", None])
        source_name = rng.choice(["bot1", "bot2", None]) if source_kind else None

        env = _make_env(text=text, type_=type_val, msg_kind=msg_kind or "text",
                         source_kind=source_kind, source_name=source_name)

        rust_hits = rust_matcher.match_envelope(
            env.text or "", env.type or "",
            msg_kind=env.msg_kind,
            source_kind=env.source.kind if env.source else None,
            source_name=env.source.name if env.source else None,
        )

        for spec in specs:
            python_hit = _python_match(spec, env)
            rust_hit = spec["id"] in rust_hits
            if python_hit != rust_hit:
                mismatches.append({
                    "trial": trial,
                    "spec_id": spec["id"],
                    "spec": spec,
                    "env_text": text,
                    "env_type": type_val,
                    "env_msg_kind": msg_kind,
                    "python_hit": python_hit,
                    "rust_hit": rust_hit,
                })

    assert len(mismatches) == 0, f"发现 {len(mismatches)} 个不匹配: {mismatches[:3]}"
