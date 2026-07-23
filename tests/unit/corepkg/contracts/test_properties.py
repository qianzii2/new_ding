# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Property-based tests for core message contracts and routing rules."""

from __future__ import annotations

import string

from hypothesis import given
from hypothesis import strategies as st

from corepkg.contracts.envelope import Envelope
from corepkg.contracts.rule import KeywordRule, TypeRule
from corepkg.contracts.semantic import IntentAction, topic_from_event, topic_from_type
from tests.unit.corepkg.asserts import expect_equal, expect_not_none

_TEXT = st.text(max_size=100)
_NONEMPTY_TEXT = st.text(min_size=1, max_size=40).filter(str.strip)


@given(action=_TEXT)
def test_event_topic_preserves_arbitrary_action(action: str) -> None:
    """验证事件主题保留任意动作值."""
    topic = topic_from_event(action)

    expect_equal(topic.kind, "event", 'topic.kind == "event"')
    expect_equal(topic.version, 1, "topic.version == 1")
    expect_equal(topic.action, action, "topic.action == action")


@given(
    type_name=_TEXT.filter(
        lambda value: (
            value
            not in {
                "order.query",
                "order.help",
                "order.issue",
                "urgent",
                "swap",
                "oncall.today",
                "tick.fire",
                "erp.message",
                "dingtalk.message",
            }
        )
    )
)
def test_unknown_type_always_maps_to_unknown(type_name: str) -> None:
    """验证未知消息类型始终映射为 UNKNOWN."""
    topic = topic_from_type(type_name)

    expect_equal(topic.kind, "intent", 'topic.kind == "intent"')
    expect_equal(topic.version, 1, "topic.version == 1")
    expect_equal(topic.action, IntentAction.UNKNOWN, "topic.action == IntentAction.UNKNOWN")


@given(
    prefix=st.text(alphabet=string.ascii_letters + string.digits, min_size=1, max_size=40),
    suffix=st.text(alphabet=string.ascii_letters + string.digits, min_size=1, max_size=40),
)
def test_double_star_type_rule_accepts_all_descendants(prefix: str, suffix: str) -> None:
    """验证双星号类型规则接受所有后代类型."""
    rule = TypeRule(f"{prefix}.**")
    matched = rule.matches(Envelope(type=f"{prefix}.{suffix}"))
    expect_not_none(matched, "双星号规则应匹配后代类型")


@given(keyword=st.text(alphabet=string.ascii_letters, min_size=1, max_size=40))
def test_keyword_rule_is_case_insensitive(keyword: str) -> None:
    """验证关键字规则忽略大小写."""
    rule = KeywordRule(keyword.upper())
    matched = rule.matches(Envelope(text=f"before {keyword.lower()} after"))
    expect_not_none(matched, "关键字规则应忽略大小写")


@given(hop_count=st.integers())
def test_with_hop_preserves_original_envelope(hop_count: int) -> None:
    """验证更新跳数不会修改原 Envelope."""
    original = Envelope(hop_count=0)

    changed = original.with_hop(hop_count)

    expect_equal(original.hop_count, 0, "original.hop_count == 0")
    expect_equal(changed.hop_count, hop_count, "changed.hop_count == hop_count")
    expect_equal(changed.id, original.id, "changed.id == original.id")
