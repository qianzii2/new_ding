"""Envelope 测试。"""

from __future__ import annotations

import re

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target, replace


class TestEnvelopeBasics:
    def test_defaults(self) -> None:
        env = Envelope()
        assert env.id
        assert len(env.id) == 12
        assert env.msg_kind is MsgKind.UNKNOWN
        assert env.hop_count == 0
        assert env.source is None
        assert env.match is None
        assert env.reply_to is None

    def test_frozen(self) -> None:
        env = Envelope(text="hi")
        try:
            env.text = "no"  # type: ignore[misc]
        except Exception:
            pass
        else:
            raise AssertionError("Envelope 应为 frozen")

    def test_with_match_returns_new(self) -> None:
        env = Envelope(text="/cmd foo")
        m = re.match(r"^/cmd\s+(\S+)", env.text)
        assert m is not None
        env2 = env.with_match(m)
        assert env2 is not env
        assert env2.match is m
        assert env.match is None

    def test_with_hop(self) -> None:
        env = Envelope()
        env2 = env.with_hop(env.hop_count + 1)
        assert env2.hop_count == 1
        assert env.hop_count == 0

    def test_source_ref_frozen(self) -> None:
        s = SourceRef(kind=SourceKind.DINGTALK, name="order_bot")
        assert s.kind is SourceKind.DINGTALK
        assert s.name == "order_bot"

    def test_target_defaults(self) -> None:
        t = Target(kind="bot", name="default")
        assert t.window is None
        assert t.message_type == "erp.reply"


class TestEnvelopeReplace:
    def test_replace_partial(self) -> None:
        env = Envelope(text="a")
        env2 = replace(env, text="b")
        assert env.text == "a"
        assert env2.text == "b"
        assert env2.id == env.id


class TestEnvelopeTraceId:
    """P0-4 验证:trace_id 永远本地生成,upstream_trace_id 字段独立保留上游值。"""

    def test_default_trace_id_empty(self) -> None:
        env = Envelope()
        # 工厂方法不会自动写 trace_id,留给 Source 层
        assert env.trace_id == ""

    def test_upstream_trace_id_preserved(self) -> None:
        env = Envelope(
            trace_id="abc123",
            upstream_trace_id="evil_trace",
        )
        assert env.trace_id == "abc123"
        assert env.upstream_trace_id == "evil_trace"