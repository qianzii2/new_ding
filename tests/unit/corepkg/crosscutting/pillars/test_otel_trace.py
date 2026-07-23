# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""OTel TracePillar 测试。."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from tests.unit.corepkg.asserts import (
    expect_equal,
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
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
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
        topic=topic_from_type(type_),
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
            topic=None,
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
            await asyncio.sleep(0)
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

        await app.dispatch(_env(type_="order.query"))
        spans = exporter.get_finished_spans()
        expect_true(
            any(s.name == "dispatch.order.query" for s in spans),
            'any(s.name == "dispatch.order.query" for s in spans)',
        )

    @staticmethod
    async def test_dispatch_use_otel_trace_false_no_span() -> None:
        @handler(rules=[KeywordRule("hi")], block=False)
        async def h(env: Envelope, send: Any) -> None:
            del env, send
            await asyncio.sleep(0)

        app = App(use_otel_trace=False)
        bot = _make_bot("b")
        app.peers.register(bot)
        app.register_handler(h)

        await app.dispatch(_env(type_="order.query"))
        # 由于 use_otel_trace=False,exporter 收不到任何 span
        # 直接验证 app.container.trace is None
        expect_none(app.container.trace, "app.container.trace is None")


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
            topic=topic_from_type("order.query"),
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
            topic=None,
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
                topic=None,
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
            topic=topic_from_type("order.query"),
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
                topic=topic_from_type(type_str),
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
            topic=topic_from_type("custom.thing"),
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
            topic=topic_from_type("order.query"),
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


__all__ = [
    "TestAppUseOtelTraceFlag",
    "TestDispatchEmitsSpan",
    "TestOTelTracePillarBegin",
    "TestOTelTracePillarEnd",
    "TestOTelTracePillarRecord",
    "TestPR8MessagingSemConv",
]
