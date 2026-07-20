# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""OTel TracePillar - 实现 TracePillar Protocol(begin/record/end).

PR-6 引入:
- 默认装到 App;``App(use_otel_trace=False)`` 时不装,走老 TraceStore 路径。
- begin(env) → start_span + 返回 trace_id_hex[:12](与 TraceStore.uuid4.hex[:12] 等长)。
- record(tid, **kw) → span.add_event(把 kw 转成 attrs)。
- end(tid) → span.end()。
- otlp_endpoint=None → 用 ConsoleSpanExporter(本地调试可见);
  否则用 OTLPSpanExporter 发到 collector。

PR-18 重设计:
- 本类**不再自动设置全局 tracer provider**(旧实现用 OTelTracePillar._initialized
  类级开关,会污染测试 / 多 App 实例)。需要显式注入 tracer_provider,或在生产
  启动期调用 ``corepkg.crosscutting.pillars.otel_trace.bootstrap_telemetry()``
  一次性配置;未配置时走 no-op TracerProvider,产生 no-op span。
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.semconv.trace import SpanAttributes

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope

logger = get_logger(__name__)


def bootstrap_telemetry(
    *,
    service_name: str = "new_ding",
    otlp_endpoint: str | None = None,
    use_console_exporter: bool = False,
) -> TracerProvider:
    """一次性设置全局 TracerProvider.

    生产入口应在 App 启动前调用一次.

    Args:
        service_name: 服务名称.
        otlp_endpoint: OTLP 导出端点.
        use_console_exporter: 是否启用控制台导出器.

    Returns:
        TracerProvider: TracerProvider 实例,便于测试断言.
        重复调用是幂等的:已有 provider 时直接返回,
        不重新创建(避免 exporter 重复 + spans 重复).
    """
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (  # ruff:ignore[import-outside-top-level]
        OTLPSpanExporter,
    )

    existing = trace.get_tracer_provider()
    if isinstance(existing, TracerProvider):
        # 已有 SDK provider,不再覆盖。
        logger.debug(
            "bootstrap_telemetry: 全局 TracerProvider 已存在,跳过 | service_name=%s",
            service_name,
        )
        return existing
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    if otlp_endpoint is not None:
        exporter = OTLPSpanExporter(
            endpoint=otlp_endpoint,
            insecure=True,
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
    elif use_console_exporter or os.environ.get("OTEL_CONSOLE_EXPORTER") == "1":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
    logger.info(
        "bootstrap_telemetry: 设置全局 TracerProvider | service_name=%s | otlp=%s",
        service_name,
        otlp_endpoint,
    )
    return provider


class _OTelTracePillar:
    """实现 platform.runtime.ports.TracePillar.

    - tracer_provider=None 时使用当前全局 TracerProvider(no-op 也兼容).
    - 不再负责初始化全局 provider;调用方应主动 bootstrap.
    """

    def __init__(
        self,
        *,
        service_name: str = "new_ding",
        otlp_endpoint: str | None = None,
        use_console_exporter: bool | None = None,
        tracer_provider: Any | None = None,
    ) -> None:
        # PR-18:如果既没传 tracer_provider 也没传 otlp_endpoint/console,
        # 我们不主动设置全局——这会让测试在没显式 bootstrap 时退化为 no-op,
        # 避免旧实现用 _initialized 类开关跨实例/跨测试污染的状态。
        if tracer_provider is None and (
            otlp_endpoint is not None
            or use_console_exporter is True
            or os.environ.get("OTEL_CONSOLE_EXPORTER") == "1"
        ):
            tracer_provider = bootstrap_telemetry(
                service_name=service_name,
                otlp_endpoint=otlp_endpoint,
                use_console_exporter=bool(use_console_exporter),
            )

        self._tracer = (
            tracer_provider.get_tracer(service_name)
            if tracer_provider is not None
            else trace.get_tracer(service_name)
        )
        self._active: dict[str, Any] = {}

    def begin(self, env: Envelope) -> str:
        """开始 trace.

        Args:
            env: Envelope.

        Returns:
            str: trace_id_hex[:12].
        """
        attrs: dict[str, Any] = {}
        if env.source is not None:
            attrs[SpanAttributes.MESSAGING_SYSTEM] = env.source.kind.value
            attrs[SpanAttributes.MESSAGING_DESTINATION_NAME] = env.source.name
        attrs[SpanAttributes.MESSAGING_OPERATION] = "process"
        attrs[SpanAttributes.MESSAGING_MESSAGE_ID] = env.id
        # PR-8:SemConv 注入 topic.action 作为 messaging.destination_kind,
        # 同时记录完整 kind / version / action 三元组到 span attributes
        if env.topic is not None:
            attrs[SpanAttributes.MESSAGING_DESTINATION_KIND] = env.topic.action
            attrs["semantic.kind"] = env.topic.kind
            attrs["semantic.version"] = env.topic.version
            attrs["semantic.action"] = env.topic.action

        span = self._tracer.start_span(
            f"dispatch.{env.type}",
            attributes=attrs,
        )
        sc = span.get_span_context()
        trace_id_hex = format(sc.trace_id, "032x")[:12]
        self._active[trace_id_hex] = span
        return trace_id_hex

    def record(self, trace_id: str, **kw: Any) -> None:
        """记录 span event.

        Args:
            trace_id: trace ID.
            **kw: 事件属性.
        """
        span = self._active.get(trace_id)
        if span is None:
            return
        kind = kw.pop("kind", "record")
        attrs = {k: _to_otel_value(v) for k, v in kw.items()}
        span.add_event(name=kind, attributes=attrs)

    def end(self, trace_id: str) -> None:
        """结束 trace.

        Args:
            trace_id: trace ID.
        """
        span = self._active.pop(trace_id, None)
        if span is not None:
            span.end()


def _to_otel_value(v: Any) -> str | int | bool | float:
    if isinstance(v, (str, int, bool, float)):
        return v
    return str(v)


OTelTracePillar = _OTelTracePillar


__all__ = ["OTelTracePillar", "bootstrap_telemetry"]
