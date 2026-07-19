"""OTel TracePillar 测试。"""

from __future__ import annotations

from typing import Any

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.runtime.handler import handler
from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar
from corepkg.runtime.peer import BotInstance
from corepkg.contracts.rule import KeywordRule
from corepkg.contracts.semantic import IntentAction, topic_from_type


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
def pillar_factory():
    """每个测试一个独立 TracerProvider + InMemoryExporter。"""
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

class TestOTelTracePillarBegin:
    def test_begin_creates_span(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        assert len(tid) == 12
        pillar.end(tid)
        spans = exporter.get_finished_spans()
        assert len(spans) == 1

    def test_begin_span_has_messaging_attrs(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env(type_="order.query"))
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        assert attrs.get("messaging.system") == "dingtalk"
        assert attrs.get("messaging.destination.name") == "bot"
        assert attrs.get("messaging.operation") == "process"

    def test_begin_span_name_uses_env_type(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env(type_="order.issue"))
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        assert span.name == "dispatch.order.issue"

    def test_begin_span_includes_message_id(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        assert dict(span.attributes or {}).get("messaging.message.id") == "env123"

    def test_begin_omits_destination_kind_when_topic_none(
        self, pillar_factory,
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
        assert "messaging.destination.kind" not in attrs

    def test_begin_returns_12_char_trace_id(self, pillar_factory) -> None:
        pillar, _ = pillar_factory()
        tid = pillar.begin(_env())
        assert len(tid) == 12
        assert all(c in "0123456789abcdef" for c in tid)


class TestOTelTracePillarRecord:
    def test_record_adds_event(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        pillar.record(tid, kind="intent", intents=2)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        event_kinds = [e.name for e in span.events]
        assert "intent" in event_kinds

    def test_record_unknown_trace_id_is_noop(self, pillar_factory) -> None:
        pillar, _ = pillar_factory()
        pillar.record("nonexistent", kind="intent", intents=1)


class TestOTelTracePillarEnd:
    def test_end_ends_span(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        tid = pillar.begin(_env())
        assert len(exporter.get_finished_spans()) == 0
        pillar.end(tid)
        assert len(exporter.get_finished_spans()) == 1

    def test_end_unknown_trace_id_is_noop(self, pillar_factory) -> None:
        pillar, _ = pillar_factory()
        pillar.end("nonexistent")


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------

class TestAppUseOtelTraceFlag:
    def test_default_installs_otel_pillar(self) -> None:
        from app import App
        app = App()
        assert app.container.trace is not None
        assert isinstance(app.container.trace, OTelTracePillar)

    def test_use_otel_trace_false_keeps_trace_store(self) -> None:
        from app import App
        app = App(use_otel_trace=False)
        assert app.container.trace is None
        assert app.trace_store is not None


# ---------------------------------------------------------------------------
# dispatch 集成
# ---------------------------------------------------------------------------

class TestDispatchEmitsSpan:
    async def test_dispatch_emits_span(self, pillar_factory) -> None:
        """PR-18:OTel 不再偷偷装全局 provider,所以可以直接用 App() 默认构造,
        然后用 install_pillar 替换 trace 实现为测试专用 TracerProvider。
        """
        from app import App

        @handler(rules=[KeywordRule("hi")], block=False,
                 send_to=[Target(kind="bot", name="outbound")])
        async def h(env, send):
            await send.text("hello")

        pillar, exporter = pillar_factory()
        app = App(use_otel_trace=False)
        # 用测试专用 pillar 替换默认 TraceStore
        app.container.install(trace=pillar)

        bot = BotInstance(
            name="outbound", app_key="k", app_secret="s", robot_code="r",
            conversation_windows={"default": "x"},
            webhooks={"default": "https://example.com/hook"},
        )
        app.peers.register(bot)
        app.register_handler(h)

        await app.dispatch(_env(type_="order.query"))
        spans = exporter.get_finished_spans()
        assert any(s.name == "dispatch.order.query" for s in spans)

    async def test_dispatch_use_otel_trace_false_no_span(
        self, pillar_factory,
    ) -> None:
        from app import App

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h(env, send):
            pass

        app = App(use_otel_trace=False)
        bot = BotInstance(
            name="b", app_key="k", app_secret="s", robot_code="r",
            conversation_windows={"default": "x"},
            webhooks={"default": "https://example.com/hook"},
        )
        app.peers.register(bot)
        app.register_handler(h)

        await app.dispatch(_env(type_="order.query"))
        # 由于 use_otel_trace=False,exporter 收不到任何 span
        # 直接验证 app.container.trace is None
        assert app.container.trace is None


__all__ = [
    "TestOTelTracePillarBegin",
    "TestOTelTracePillarRecord",
    "TestOTelTracePillarEnd",
    "TestAppUseOtelTraceFlag",
    "TestDispatchEmitsSpan",
    "TestPR8MessagingSemConv",  # PR-8
]


# ---------------------------------------------------------------------------
# PR-8:messaging semconv 展开
# ---------------------------------------------------------------------------

class TestPR8MessagingSemConv:
    def test_span_includes_messaging_ingress_kind(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x", type="order.query",
            msg_kind=MsgKind.TEXT, text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            topic=topic_from_type("order.query"),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        # MESSAGING_DESTINATION_KIND 实际 = "messaging.destination_kind"
        assert attrs.get("messaging.destination_kind") == "order.query"

    def test_span_omits_ingress_kind_when_topic_none(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x", type="custom",
            msg_kind=MsgKind.TEXT, text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            topic=None,
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        assert "messaging.destination_kind" not in attrs

    def test_messaging_system_uses_source_kind_value(
        self, pillar_factory,
    ) -> None:
        for kind, expected in [
            (SourceKind.DINGTALK, "dingtalk"),
            (SourceKind.ERP, "erp"),
            (SourceKind.TICK, "tick"),
        ]:
            pillar, exporter = pillar_factory()
            env = Envelope(
                id="x", type="t",
                msg_kind=MsgKind.TEXT, text="hi",
                source=SourceRef(kind=kind, name="bot"),
                topic=None,
            )
            tid = pillar.begin(env)
            pillar.end(tid)
            span = exporter.get_finished_spans()[0]
            attrs = dict(span.attributes or {})
            assert attrs["messaging.system"] == expected, (
                f"{kind} → {attrs.get('messaging.system')}"
            )

    def test_messaging_operation_is_process(self, pillar_factory) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x", type="order.query",
            msg_kind=MsgKind.TEXT, text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            topic=topic_from_type("order.query"),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        assert dict(span.attributes or {})["messaging.operation"] == "process"

    def test_dispatch_known_action_uses_action_string(self, pillar_factory) -> None:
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
                id="x", type=type_str,
                msg_kind=MsgKind.TEXT, text="hi",
                source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
                topic=topic_from_type(type_str),
            )
            tid = pillar.begin(env)
            pillar.end(tid)
            span = exporter.get_finished_spans()[0]
            attrs = dict(span.attributes or {})
            assert attrs.get("messaging.destination_kind") == expected

    def test_dispatch_unknown_action_falls_back_to_unknown(
        self, pillar_factory,
    ) -> None:
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x", type="custom.thing",
            msg_kind=MsgKind.TEXT, text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            topic=topic_from_type("custom.thing"),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        assert attrs.get("messaging.destination_kind") == "unknown"

    def test_span_records_full_semantic_triple(self, pillar_factory) -> None:
        """PR-8 增强:span attrs 含 semantic.kind / version / action 三元组。"""
        pillar, exporter = pillar_factory()
        env = Envelope(
            id="x", type="order.query",
            msg_kind=MsgKind.TEXT, text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            topic=topic_from_type("order.query"),
        )
        tid = pillar.begin(env)
        pillar.end(tid)
        span = exporter.get_finished_spans()[0]
        attrs = dict(span.attributes or {})
        assert attrs["semantic.kind"] == "intent"
        assert attrs["semantic.version"] == 1
        assert attrs["semantic.action"] == IntentAction.ORDER_QUERY