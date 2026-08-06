# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""OTel TracePillar - 实现 TracePillar Protocol(begin/record/end).

PR-6 引入:
- 默认装到 App;``App(use_otel_trace=False)`` 时不装,走老 TraceStore 路径.
- begin(env) -> start_span + 返回 trace_id_hex[:12](与 TraceStore.uuid4.hex[:12] 等长).
- record(tid, **kw) -> span.add_event(把 kw 转成 attrs).
- end(tid) -> span.end().
- otlp_endpoint=None -> 用 ConsoleSpanExporter(本地调试可见);
  否则用 OTLPSpanExporter 发到 collector.

PR-18 重设计:
- 本类**不再自动设置全局 tracer provider**(旧实现用 OTelTracePillar._initialized
  类级开关,会污染测试 / 多 App 实例).需要显式注入 tracer_provider,或在生产
  启动期调用 ``corepkg.crosscutting.pillars.otel_trace.bootstrap_telemetry()``
  一次性配置;未配置时走 no-op TracerProvider,产生 no-op span.

PR-20 采样策略:
- 支持 TraceIdRatioBased 采样
- 错误必留: 即使被采样丢弃,发生错误时仍会记录
- 采样统计: 每 N 条输出一次采样率
"""

from __future__ import annotations

import os
import random
from typing import TYPE_CHECKING, Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.sdk.trace.sampling import (
    ALWAYS_ON,
    ParentBased,
    TraceIdRatioBased,
)
from opentelemetry.semconv.trace import SpanAttributes

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope

logger = get_logger(__name__)


# =============================================================================
# 采样器工厂
# =============================================================================


def _create_sampler(sample_rate: float) -> ParentBased:
    """创建采样器.

    ParentBased 确保有父 span 时跟随父 span,无父 span 时按比例采样.

    Args:
        sample_rate: 采样率 (0.0-1.0),1.0 表示全采样.

    Returns:
        采样器实例.
    """
    if sample_rate >= 1.0:
        return ParentBased(ALWAYS_ON)
    return ParentBased(TraceIdRatioBased(sample_rate))


# =============================================================================
# bootstrap_telemetry
# =============================================================================


def bootstrap_telemetry(
    *,
    service_name: str = "new_ding",
    otlp_endpoint: str | None = None,
    use_console_exporter: bool = False,
    sample_rate: float = 1.0,
) -> TracerProvider:
    """一次性设置全局 TracerProvider.

    生产入口应在 App 启动前调用一次.

    Args:
        service_name: 服务名称.
        otlp_endpoint: OTLP 导出端点.
        use_console_exporter: 是否启用控制台导出器.
        sample_rate: 采样率 (0.0-1.0),默认 1.0 全采样.

    Returns:
        TracerProvider: TracerProvider 实例,便于测试断言.
        重复调用是幂等的:已有 provider 时直接返回,
        不重新创建(避免 exporter 重复 + spans 重复).
    """
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
        OTLPSpanExporter,
    )

    existing = trace.get_tracer_provider()
    if isinstance(existing, TracerProvider):
        logger.debug(
            "bootstrap_telemetry: 全局 TracerProvider 已存在,跳过 | service_name=%s",
            service_name,
        )
        return existing

    resource = Resource.create({"service.name": service_name})
    sampler = _create_sampler(sample_rate)
    provider = TracerProvider(resource=resource, sampler=sampler)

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
        "bootstrap_telemetry: 设置全局 TracerProvider | "
        "service_name=%s | otlp=%s | sample_rate=%.2f",
        service_name,
        otlp_endpoint,
        sample_rate,
    )
    return provider


# =============================================================================
# OTelTracePillar
# =============================================================================


class _OTelTracePillar:
    """实现 platform.runtime.ports.TracePillar.

    - tracer_provider=None 时使用当前全局 TracerProvider(no-op 也兼容).
    - 不再负责初始化全局 provider;调用方应主动 bootstrap.
    - 支持采样率和错误保留策略.
    """

    def __init__(
        self,
        *,
        service_name: str = "new_ding",
        otlp_endpoint: str | None = None,
        use_console_exporter: bool | None = None,
        tracer_provider: Any | None = None,
        sample_rate: float = 1.0,
        always_keep_errors: bool = True,
        rng: random.Random | None = None,
    ) -> None:
        """初始化 OTelTracePillar.

        Args:
            service_name: 服务名称.
            otlp_endpoint: OTLP 导出端点.
            use_console_exporter: 是否启用控制台导出器.
            tracer_provider: 显式注入的 TracerProvider.
            sample_rate: 采样率 (0.0-1.0),默认 1.0 全采样.
            always_keep_errors: 是否始终保留错误 trace,默认 True.
            rng: 可注入的随机数生成器,用于测试.
        """
        if tracer_provider is None and (
            otlp_endpoint is not None
            or use_console_exporter is True
            or os.environ.get("OTEL_CONSOLE_EXPORTER") == "1"
        ):
            tracer_provider = bootstrap_telemetry(
                service_name=service_name,
                otlp_endpoint=otlp_endpoint,
                use_console_exporter=bool(use_console_exporter),
                sample_rate=sample_rate,
            )

        self._tracer = (
            tracer_provider.get_tracer(service_name)
            if tracer_provider is not None
            else trace.get_tracer(service_name)
        )
        self._active: dict[str, Any] = {}
        self._sample_rate = sample_rate
        self._always_keep_errors = always_keep_errors
        self._rng = rng or random.Random()

        # 采样统计
        self._sampled_count = 0
        self._dropped_count = 0
        self._error_count = 0
        self._total_count = 0
        self._stats_interval = 100  # 每 100 条输出一次统计

    @property
    def sample_rate(self) -> float:
        """当前采样率."""
        return self._sample_rate

    @property
    def sampling_stats(self) -> dict[str, float | int]:
        """采样统计信息."""
        total = self._sampled_count + self._dropped_count
        return {
            "total": total,
            "sampled": self._sampled_count,
            "dropped": self._dropped_count,
            "errors": self._error_count,
            "actual_rate": self._sampled_count / total if total > 0 else 0.0,
        }

    def _should_sample(
        self,
        *,
        has_error: bool = False,
    ) -> bool:
        """决定是否采样.

        Args:
            has_error: 是否有错误发生.

        Returns:
            True 表示采样, False 表示丢弃.
        """
        self._total_count += 1

        # 错误保留: 即使被采样丢弃,错误也要记录
        if has_error and self._always_keep_errors:
            self._error_count += 1
            self._sampled_count += 1  # 错误保留计入采样
            return True

        # 全采样模式
        if self._sample_rate >= 1.0:
            return True

        # 按概率采样
        should_sample = self._rng.random() < self._sample_rate

        if should_sample:
            self._sampled_count += 1
        else:
            self._dropped_count += 1

        # 定期输出统计
        if self._total_count % self._stats_interval == 0:
            total = self._sampled_count + self._dropped_count
            actual_rate = self._sampled_count / total if total > 0 else 0.0
            logger.debug(
                "OTel trace sampling stats | total=%d | sampled=%d | "
                "dropped=%d | errors=%d | actual_rate=%.2f",
                total,
                self._sampled_count,
                self._dropped_count,
                self._error_count,
                actual_rate,
            )

        return should_sample

    # 采样丢弃时, 让 begin() 返回这个 sentinel 字符串而不是 None.
    # 这样 App._dispatch_with_trace(env, tid) 不必 None-check;
    # record/end 见此前缀便 noop, 不污染 OTel SDK.
    _SAMPLED_OUT_PREFIX = "_sampled_out_"

    def begin(self, env: Envelope) -> str:
        """开始 trace.

        Args:
            env: Envelope.

        Returns:
            str: trace_id_hex[:12]; 采样丢弃时返回 ``_sampled_out_<id>``
            (``record`` / ``end`` 都会按此前缀 noop).
        """
        # P0-4 修复: 历史实现用 ``"error" in env.type.lower()`` 嗅探错误,
        # 不可靠 (任何 type 字段含 ``error`` 子串都被当成错误, 包括合法消息
        # 类型 ``error_status``). 改为按 env.type 预设错误类别常量严格匹配.
        env_type = (env.type or "").lower()
        has_error = env_type in {"error", "exception", "failed", "exception_event"}
        should_sample = self._should_sample(has_error=has_error)

        if not should_sample:
            # 生成 sentinel trace_id, 与 _active 字典解耦, 不会触发 record/end.
            import uuid as _uuid

            return f"{self._SAMPLED_OUT_PREFIX}{_uuid.uuid4().hex[:8]}"

        attrs: dict[str, Any] = {}
        if env.source is not None:
            attrs[SpanAttributes.MESSAGING_SYSTEM] = env.source.kind.value
            attrs[SpanAttributes.MESSAGING_DESTINATION_NAME] = env.source.name
        attrs[SpanAttributes.MESSAGING_OPERATION] = "process"
        attrs[SpanAttributes.MESSAGING_MESSAGE_ID] = env.id

        # 标记是否被采样 (用于后端识别)
        attrs["app.sampled"] = should_sample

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
        # P0-3 fix: begin() 对采样丢弃返回 sentinel 字符串, 此处短路避免
        # 在 OTel 未持有 span 的情况下调用 ``add_event`` 触发 RuntimeError.
        if trace_id.startswith(self._SAMPLED_OUT_PREFIX):
            return
        span = self._active.get(trace_id)
        if span is None:
            return

        kind = kw.pop("kind", "record")

        # 错误记录
        if kind == "error" and self._always_keep_errors:
            self._error_count += 1

        attrs = {k: _to_otel_value(v) for k, v in kw.items()}
        span.add_event(name=kind, attributes=attrs)

    def end(self, trace_id: str) -> None:
        """结束 trace.

        Args:
            trace_id: trace ID.
        """
        # P0-3 fix: 采样丢弃的 sentinel 字符串不入 self._active, 直接返回.
        if trace_id.startswith(self._SAMPLED_OUT_PREFIX):
            return
        span = self._active.pop(trace_id, None)
        if span is not None:
            span.end()


def _to_otel_value(v: Any) -> str | int | bool | float:
    """转换值为 OTel 兼容类型.

    Args:
        v: 任意值.

    Returns:
        str | int | bool | float: OTel 兼容的类型值.
    """
    if isinstance(v, (str, int, bool, float)):
        return v
    return str(v)


OTelTracePillar = _OTelTracePillar


__all__ = ["OTelTracePillar", "bootstrap_telemetry"]
