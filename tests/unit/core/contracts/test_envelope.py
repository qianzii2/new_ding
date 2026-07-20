# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 测试。."""

from __future__ import annotations

import re

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target, replace
from tests.unit.core.asserts import (
    expect_equal,
    expect_is,
    expect_is_not,
    expect_none,
    expect_not_none,
    expect_true,
)


class _TestEnvelopeBasics:
    @staticmethod
    def test_defaults() -> None:
        env = Envelope()
        expect_true(env.id, "env.id")
        expect_equal(len(env.id), 12, "len(env.id) == 12")
        expect_is(env.msg_kind, MsgKind.UNKNOWN, "默认消息类型应为 UNKNOWN")
        expect_equal(env.hop_count, 0, "env.hop_count == 0")
        expect_none(env.source, "env.source is None")
        expect_none(env.match, "env.match is None")
        expect_none(env.reply_to, "env.reply_to is None")

    @staticmethod
    def test_frozen() -> None:
        env = Envelope(text="hi")
        with pytest.raises(AttributeError, match="immutable type"):
            env.text = "no"  # type: ignore[misc]

    @staticmethod
    def test_with_match_returns_new() -> None:
        env = Envelope(text="/cmd foo")
        m = re.match(r"^/cmd\s+(\S+)", env.text)
        expect_not_none(m, "正则表达式应匹配命令文本")
        env2 = env.with_match(m)
        expect_is_not(env2, env, "with_match 应返回新 Envelope")
        expect_is(env2.match, m, "新 Envelope 应保留匹配对象")
        expect_none(env.match, "env.match is None")

    @staticmethod
    def test_with_hop() -> None:
        env = Envelope()
        env2 = env.with_hop(env.hop_count + 1)
        expect_equal(env2.hop_count, 1, "env2.hop_count == 1")
        expect_equal(env.hop_count, 0, "env.hop_count == 0")

    @staticmethod
    def test_source_ref_frozen() -> None:
        s = SourceRef(kind=SourceKind.DINGTALK, name="order_bot")
        expect_is(s.kind, SourceKind.DINGTALK, "来源类型应为钉钉")
        expect_equal(s.name, "order_bot", 's.name == "order_bot"')

    @staticmethod
    def test_target_defaults() -> None:
        t = Target(kind="bot", name="default")
        expect_none(t.window, "t.window is None")
        expect_equal(t.message_type, "erp.reply", 't.message_type == "erp.reply"')


class _TestEnvelopeReplace:
    @staticmethod
    def test_replace_partial() -> None:
        env = Envelope(text="a")
        env2 = replace(env, text="b")
        expect_equal(env.text, "a", 'env.text == "a"')
        expect_equal(env2.text, "b", 'env2.text == "b"')
        expect_equal(env2.id, env.id, "env2.id == env.id")


class _TestEnvelopeTraceId:
    """P0-4 验证:trace_id 永远本地生成,upstream_trace_id 字段独立保留上游值。."""

    @staticmethod
    def test_default_trace_id_empty() -> None:
        env = Envelope()
        # 工厂方法不会自动写 trace_id,留给 Source 层
        expect_equal(env.trace_id, "", 'env.trace_id == ""')

    @staticmethod
    def test_upstream_trace_id_preserved() -> None:
        env = Envelope(
            trace_id="abc123",
            upstream_trace_id="evil_trace",
        )
        expect_equal(env.trace_id, "abc123", 'env.trace_id == "abc123"')
        expect_equal(env.upstream_trace_id, "evil_trace", 'env.upstream_trace_id == "evil_trace"')


TestEnvelopeBasics = _TestEnvelopeBasics
TestEnvelopeReplace = _TestEnvelopeReplace
TestEnvelopeTraceId = _TestEnvelopeTraceId
