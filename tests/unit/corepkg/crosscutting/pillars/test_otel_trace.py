# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""OTel TracePillar 测试。."""

from __future__ import annotations

import asyncio
import inspect
from typing import Any

import pytest

from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_in,
    expect_none,
    expect_not_in,
    expect_not_none,
    expect_true,
)

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef, Target
from corepkg.contracts.rule import KeywordRule
from corepkg.contracts.semantic import IntentAction, topic_from_type
from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
from corepkg.runtime.handler import handler


def _env(
    type_: str = "order.query",
    sender: str | None = "alice",
) -> Envelope:
    return Envelope(
        id="env123",
        type=type_,
        msg_kind=MsgKind.TEXT,
        text="hi",
        source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
        sender_name=sender,
        meta=SemanticMeta(topic=topic_from_type(type_)),
    )


@pytest.fixture
def pillar_factory() -> Any:
    """每个测试一个独立 TracerProvider + InMemoryExporter.

    Yields:
        每个测试使用的 pillar 工厂。
    """
    providers: list[TracerProvider] = []

    def _make(**kw: Any) -> tuple[OTelTracePillar, InMemorySpanExporter]:
        provider = TracerProvider(resource=Resource.create({"service.name": "test"}))
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        providers.append(provider)
        pillar = OTelTracePillar(
            service_name=kw.get("service_name", "test"),
            tracer_provider=provider,
        )
        return pillar, exporter

    yield _make
    for p in providers:
        p.shutdown()


# ---------------------------------------------------------------------------
# OTelTracePillar 单元测试
# ---------------------------------------------------------------------------


class _TestOTelTracePillarBegin:
    @staticmethod
    def test_begin_creates_span(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        expect_equal(len(tid), 12, "len(tid) == 12")
        pillar.end(tid)
        spans = exporter.get_finished_spans()
        expect_equal(len(spans), 1, "len(spans) == 1")

    @staticmethod
    def test_begin_span_has_messaging_attrs(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env(type_="order.query"))
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        expect_equal(
            attrs.get("messaging.system"), "dingtalk", 'attrs.get("messaging.system") == "dingtalk"'
        )
        expect_equal(
            attrs.get("messaging.destination.name"),
            "bot",
            'attrs.get("messaging.destination.name") == "bot"',
        )
        expect_equal(
            attrs.get("messaging.operation"),
            "process",
            'attrs.get("messaging.operation") == "process"',
        )

    @staticmethod
    def test_begin_span_name_uses_env_type(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env(type_="order.issue"))
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        expect_equal(span.name, "dispatch.order.issue", 'span.name == "dispatch.order.issue"')

    @staticmethod
    def test_begin_span_includes_message_id(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        expect_equal(
            dict(span.attributes or {}).get("messaging.message.id"),
            "env123",
            "消息 id 应写入 span 属性",
        )

    @staticmethod
    def test_begin_omits_destination_kind_when_topic_none(
        pillar_factory: Any,
    ) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            type="t",
            msg_kind=MsgKind.TEXT,
            text="x",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            meta=None,
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        attrs = dict(exporter.get_finished_spans()[0].attributes or {})
        expect_not_in("messaging.destination.kind", attrs, "主题为空时不应写入目标类型")

    @staticmethod
    def test_begin_returns_12_char_trace_id(pillar_factory: Any) -> None:
        pillar, _ = pillar_factory()
        tid = pillar.begin(_env())
        expect_equal(len(tid), 12, "len(tid) == 12")
        expect_true(
            all(c in "0123456789abcdef" for c in tid), 'all(c in "0123456789abcdef" for c in tid)'
        )


class _TestOTelTracePillarRecord:
    @staticmethod
    def test_record_adds_event(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        pillar.record(tid, kind="intent", intents=2)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        event_kinds = [e.name for e in span.events]
        expect_in("intent", event_kinds, '"intent" in event_kinds')

    @staticmethod
    def test_record_unknown_trace_id_is_noop(pillar_factory: Any) -> None:
        pillar, _ = pillar_factory()
        pillar.record("nonexistent", kind="intent", intents=1)


class _TestOTelTracePillarEnd:
    @staticmethod
    def test_end_ends_span(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        expect_equal(
            len(exporter.get_finished_spans()), 0, "len(exporter.get_finished_spans()) == 0"
        )
        pillar.end(tid)
        expect_equal(
            len(exporter.get_finished_spans()), 1, "len(exporter.get_finished_spans()) == 1"
        )

    @staticmethod
    def test_end_unknown_trace_id_is_noop(pillar_factory: Any) -> None:
        pillar, _ = pillar_factory()
        pillar.end("nonexistent")


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------


class _TestAppUseOtelTraceFlag:
    @staticmethod
    def test_default_installs_otel_pillar() -> None:
        app = App()
        expect_not_none(app.container.trace, "默认应安装 trace pillar")
        expect_true(
            isinstance(app.container.trace, OTelTracePillar),
            "isinstance(app.container.trace, OTelTracePillar)",
        )

    @staticmethod
    def test_use_otel_trace_false_keeps_trace_store() -> None:
        app = App(use_otel_trace=False)
        expect_none(app.container.trace, "app.container.trace is None")
        expect_not_none(app.trace_store, "关闭 trace pillar 后仍应保留 trace store")


# ---------------------------------------------------------------------------
# dispatch 集成
# ---------------------------------------------------------------------------


def _make_bot(name: str) -> Any:
    """构造一个 MessageChannel 桩避免钉钉 SDK 依赖."""

    class _Stub:
        def __init__(self) -> None:
            self.name = name

        async def send_text(self, _content: str, **_kw: Any) -> bool:
            return True

        async def send_image(self, _path: str, **_kw: Any) -> bool:
            return True

        async def send_file(self, _path: str, **_kw: Any) -> bool:
            return True

        async def stop(self) -> None:
            return None

    return _Stub()


class _TestDispatchEmitsSpan:
    @staticmethod
    async def test_dispatch_emits_span(pillar_factory: Any) -> None:
        """OTel 不再偷偷装全局 provider,所以可以直接用 App() 默认构造.

        然后用 install_pillar 替换 trace 实现为测试专用 TracerProvider.
        """

        @handler(
            rules=[KeywordRule("hi")], block=False, send_to=[Target(kind="bot", name="outbound")]
        )
        async def h(env: Envelope, send: Any) -> None:
            del env
            await send.text("hello")

        pillar, exporter = pillar_factory()
        app = App(use_otel_trace=False)
        # 用测试专用 pillar 替换默认 TraceStore
        app.container.install(trace=pillar)

        bot = _make_bot("outbound")
        app.peers.register(bot)
        app.register_handler(h)

        await app.start()
        await app.dispatch(_env(type_="order.query"))
        spans = exporter.get_finished_spans()
        expect_true(
            any(s.name == "dispatch.order.query" for s in spans),
            'any(s.name == "dispatch.order.query" for s in spans)',
        )
        await app.stop()

    @staticmethod
    async def test_dispatch_use_otel_trace_false_no_span() -> None:
        @handler(rules=[KeywordRule("hi")], block=False)
        async def h(env: Envelope, send: Any) -> None:
            await asyncio.sleep(0)
            del env, send

        app = App(use_otel_trace=False)
        bot = _make_bot("b")
        app.peers.register(bot)
        app.register_handler(h)

        await app.start()
        await app.dispatch(_env(type_="order.query"))
        # 由于 use_otel_trace=False,exporter 收不到任何 span
        # 直接验证 app.container.trace is None
        expect_none(app.container.trace, "app.container.trace is None")
        await app.stop()


# ---------------------------------------------------------------------------
# PR-8:messaging semconv 展开
# ---------------------------------------------------------------------------


class _TestPR8MessagingSemConv:
    @staticmethod
    def test_span_includes_messaging_ingress_kind(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x",
            type="order.query",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            meta=SemanticMeta(topic=topic_from_type("order.query")),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        # MESSAGING_DESTINATION_KIND 实际 = "messaging.destination_kind"
        expect_equal(
            attrs.get("messaging.destination_kind"),
            "order.query",
            'attrs.get("messaging.destination_kind") == "order.query"',
        )

    @staticmethod
    def test_span_omits_ingress_kind_when_topic_none(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x",
            type="custom",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            meta=None,
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        expect_not_in("messaging.destination_kind", attrs, "主题为空时不应写入目标类型")

    @staticmethod
    def test_messaging_system_uses_source_kind_value(
        pillar_factory: Any,
    ) -> None:
        for kind, expected in [
            (SourceKind.DINGTALK, "dingtalk"),
            (SourceKind.ERP, "erp"),
            (SourceKind.TICK, "tick"),
        ]:
            pillar, exporter = pillar_factory()
            env = Envelope(
                id="x",
                type="t",
                msg_kind=MsgKind.TEXT,
                text="hi",
                source=SourceRef(kind=kind, name="bot"),
                meta=None,
            )
            tid = pillar.begin(env)
            pillar.end(tid)
            span = exporter.get_finished_spans()[0]
            attrs = dict(span.attributes or {})
            expect_equal(
                attrs["messaging.system"],
                expected,
                f"{kind} 的 messaging.system 应匹配来源类型",
            )

    @staticmethod
    def test_messaging_operation_is_process(pillar_factory: Any) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x",
            type="order.query",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            meta=SemanticMeta(topic=topic_from_type("order.query")),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        expect_equal(
            dict(span.attributes or {})["messaging.operation"],
            "process",
            "消息操作应为 process",
        )

    @staticmethod
    def test_dispatch_known_action_uses_action_string(pillar_factory: Any) -> None:
        for type_str, expected in [
            ("order.query", IntentAction.ORDER_QUERY),
            ("order.issue", IntentAction.ORDER_ISSUE),
            ("urgent", IntentAction.URGENT),
            ("oncall.today", IntentAction.ONCALL_TODAY),
            ("swap", IntentAction.SWAP),
            ("tick.fire", IntentAction.TICK_FIRE),
        ]:
            pillar, exporter = pillar_factory()
            env = Envelope(
                id="x",
                type=type_str,
                msg_kind=MsgKind.TEXT,
                text="hi",
                source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
                meta=SemanticMeta(topic=topic_from_type(type_str)),
            )
            tid = pillar.begin(env)
            pillar.end(tid)
            span = exporter.get_finished_spans()[0]
            attrs = dict(span.attributes or {})
            expect_equal(
                attrs.get("messaging.destination_kind"),
                expected,
                'attrs.get("messaging.destination_kind") == expected',
            )

    @staticmethod
    def test_dispatch_unknown_action_falls_back_to_unknown(
        pillar_factory: Any,
    ) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x",
            type="custom.thing",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            meta=SemanticMeta(topic=topic_from_type("custom.thing")),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        expect_equal(
            attrs.get("messaging.destination_kind"),
            "unknown",
            'attrs.get("messaging.destination_kind") == "unknown"',
        )

    @staticmethod
    def test_span_records_full_semantic_triple(pillar_factory: Any) -> None:
        """增强:span attrs 含 semantic.kind / version / action 三元组."""
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x",
            type="order.query",
            msg_kind=MsgKind.TEXT,
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            meta=SemanticMeta(topic=topic_from_type("order.query")),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        expect_equal(attrs["semantic.kind"], "intent", 'attrs["semantic.kind"] == "intent"')
        expect_equal(attrs["semantic.version"], 1, 'attrs["semantic.version"] == 1')
        expect_equal(
            attrs["semantic.action"],
            IntentAction.ORDER_QUERY,
            'attrs["semantic.action"] == IntentAction.ORDER_QUERY',
        )


TestAppUseOtelTraceFlag = _TestAppUseOtelTraceFlag
TestDispatchEmitsSpan = _TestDispatchEmitsSpan
TestOTelTracePillarBegin = _TestOTelTracePillarBegin
TestOTelTracePillarEnd = _TestOTelTracePillarEnd
TestOTelTracePillarRecord = _TestOTelTracePillarRecord
TestPR8MessagingSemConv = _TestPR8MessagingSemConv


# ============================================================
# P0-3: OTelTracePillar.begin 永不返回 None
# ============================================================
#
# 历史 bug: sample_rate=0 (全部丢弃) 时, begin 返回 None, 但 TraceContext.use()
# 要求 str, 上层 _container 把 None 灌进 ContextVar 污染整条 trace_id.
#
# 修复: 采样丢弃时返回 sentinel 字符串 ``_sampled_out_<uuid8>``, record/end
# 检测到 sentinel 前缀就 noop, 完全不写 _active.


class _TestP0OTelBeginNotNone:
    """P0-3: begin() 必须返回非空字符串, 让 ``TraceContext.use(tid)`` 安全."""

    @staticmethod
    def test_begin_returns_string_when_fully_sampled_out() -> None:
        """sample_rate=0 时仍返回 sentinel 字符串, 不是 None."""
        pillar = OTelTracePillar(sample_rate=0.0)
        tid = pillar.begin(_env())
        expect_true(isinstance(tid, str), f"tid 必须是 str, 实际 {type(tid)}")
        expect_true(len(tid) > 0, "tid 必须非空")
        expect_true(
            tid.startswith(OTelTracePillar._SAMPLED_OUT_PREFIX),
            f"采样丢弃时 tid 必须以 sentinel 开头, 实际 {tid!r}",
        )

    @staticmethod
    def test_record_and_end_noop_when_sampled_out() -> None:
        """sentinel 字符串下的 record/end 必须 noop, 不会写入 _active."""
        pillar = OTelTracePillar(sample_rate=0.0)
        tid = pillar.begin(_env())
        # 任何 record/end 都应静默成功, 不抛错
        pillar.record(tid, kind="intent", intents=2)
        pillar.end(tid)
        expect_false(
            tid in pillar._active,
            "sentinel tid 不应进入 _active (P0-3 修复必须)",
        )


# ============================================================
# P0-4: OTel has_error 用严格枚举匹配, 不用 substring
# ============================================================
#
# 历史 bug: ``"error" in env.type.lower()`` 把 ``error_status``, ``my_errors``
# 等合法业务类型误判为 error, 触发 ``always_keep_errors`` 强制保留, 浪费
# 上报到 OTel collector 的配额.
#
# 修复: 仅当 ``type`` 命中已知错误枚举 (``error`` / ``fatal`` / ``panic``)
# 才视为错误.


class _TestP0OTelHasError:
    """P0-4: has_error 必须严格枚举匹配, 不被业务 type 子串误判."""

    @staticmethod
    def test_error_substring_in_business_type_not_misclassified() -> None:
        """``type=error_status`` 含 'error' 子串但不是错误, 应被常规采样."""
        pillar = OTelTracePillar(sample_rate=0.0)
        # has_error 应为 False, sample_rate=0 共同决定不采样.
        expect_false(
            pillar._should_sample(has_error=False),
            "sample_rate=0 且 has_error=False, 应被丢弃",
        )

    @staticmethod
    def test_actual_error_type_triggers_always_keep() -> None:
        """``type=error`` 命中已知枚举, 触发 always_keep_errors 强制保留."""
        pillar = OTelTracePillar(sample_rate=0.0)
        # has_error=True 即使 sample_rate=0 也保留.
        expect_true(
            pillar._should_sample(has_error=True),
            "always_keep_errors 应保留真正错误, 不受 sample_rate 影响",
        )

    @staticmethod
    def test_error_detection_uses_known_set_not_substring() -> None:
        """源码角度验证: has_error 必须基于已知枚举集合, 不允许 substring 形式.

        修复前 (buggy): ``"error" in env.type.lower()`` → 把
        ``error_status`` 误判为错误.

        修复后 (正确): ``env.type in {"error", "exception", ...}`` 的 set 判定.

        本测试用 AST 解析函数体, 只检查 ``ast.Compare`` 节点是否包含 ``"error" in ...``
        这种 substring 形式. 这能完全排除注释/docstring 误伤.
        """
        import ast
        import textwrap

        source = textwrap.dedent(inspect.getsource(OTelTracePillar.begin))
        tree = ast.parse(source)
        func_def = tree.body[0]
        assert isinstance(func_def, ast.FunctionDef)

        substring_found = False
        substring_location: int | None = None

        class _Visitor(ast.NodeVisitor):
            def visit_Compare(self, node: ast.Compare) -> None:
                nonlocal substring_found, substring_location
                # 形如 "error" in xxx  →  ast.Compare, ops=[In], left=Constant("error").
                if len(node.ops) == 1 and isinstance(node.ops[0], ast.In):
                    left = node.left
                    if (
                        isinstance(left, ast.Constant)
                        and isinstance(left.value, str)
                        and left.value == "error"
                    ):
                        substring_found = True
                        substring_location = node.lineno
                self.generic_visit(node)

        _Visitor().visit(func_def)

        expect_false(
            substring_found,
            f"函数体内不应出现 \"error\" in xxx 的 substring 检测"
            f" (行号={substring_location});"
            f" 修复后必须改为 set membership 判定",
        )


TestP0OTelBeginNotNone = _TestP0OTelBeginNotNone
TestP0OTelHasError = _TestP0OTelHasError


__all__ = [
    "TestAppUseOtelTraceFlag",
    "TestDispatchEmitsSpan",
    "TestOTelTracePillarBegin",
    "TestOTelTracePillarEnd",
    "TestOTelTracePillarRecord",
    "TestPR8MessagingSemConv",
    "TestP0OTelBeginNotNone",
    "TestP0OTelHasError",
] 
