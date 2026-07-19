"""Platform runtime — 引擎骨架(handler / matching / sender / event / peer / ...)。

承载运行时调度的核心逻辑：不依赖任何 SDK、不依赖具体适配器实现。

Container(组合根)与 pillar Protocol 在 ``platform.crosscutting`` 下;
import 时通过 ``from corepkg.crosscutting import Container`` 显式声明。
"""
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import (
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
    PeerHealthChanged,
    PeerDied,
    PeerRestarted,
)
from corepkg.runtime.handler import (
    HandlerOutcome,
    HandlerSpec,
    call_handler,
    handler,
    spec_from,
    validate_signature,
)
from corepkg.runtime.idempotency import (
    IdempotencyCache,
    InMemoryIdempotencyCache,
)
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.matching import HOP_LIMIT, HandlerGroup
# ports.py 只导出 MessageChannel, EventStream, Storage, Cache, CrawlerClient
from corepkg.runtime.ports import EventStream, MessageChannel, Storage, Cache, CrawlerClient
from corepkg.runtime.reconnect import ReconnectFSM
from corepkg.runtime.sender import (
    NotSupportedForErpError,
    SendResult,
    Sender,
    apply_intents,
    # resilience
    CircuitBreakerRegistry,
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitState,
    CircuitOpenError,
    RetryConfig,
    DEFAULT_RETRY_CONFIG,
)
from corepkg.runtime.resilience import with_retry
from corepkg.runtime.source import DispatchFn, Source, StubSink, StubSource
from corepkg.runtime.trace import (
    TraceContext,
    current_trace_id,
    reset_trace_id,
    set_trace_id,
)
from corepkg.runtime.health_monitor import (
    PhiAccrualMonitor,
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
    PeerHealthStatus,
    HealthStatus,
    create_health_monitor_from_config,
)


def __getattr__(name: str):  # pragma: no cover - 延迟加载兼容旧路径
    """延迟 peer 子模块导出,避免 runtime.__init__ 触发 adapters 依赖。"""
    if name in {"Peer", "PeerRegistry", "BotInstance", "ErpInstance", "DingtalkToken"}:
        from corepkg.runtime import peer as _peer
        return getattr(_peer, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "EventBus",
    "HandlerFailed",
    "IntentRaised",
    "MessageDelivered",
    "PeerHealthChanged",
    "PeerDied",
    "PeerRestarted",
    "handler", "HandlerSpec", "HandlerOutcome", "spec_from",
    "call_handler", "validate_signature",
    "IdempotencyCache", "InMemoryIdempotencyCache",
    "new_envelope_id", "new_trace_id",
    "get_logger",
    "HandlerGroup", "HOP_LIMIT",
    "Source", "StubSource", "StubSink", "DispatchFn",
    "MessageChannel", "EventStream",
    "Storage", "Cache", "CrawlerClient",
    "ReconnectFSM",
    "Sender", "SendResult", "NotSupportedForErpError", "apply_intents",
    "TraceContext", "current_trace_id", "set_trace_id", "reset_trace_id",
    # resilience
    "CircuitBreakerRegistry", "CircuitBreaker", "CircuitBreakerConfig",
    "CircuitState", "CircuitOpenError", "RetryConfig", "DEFAULT_RETRY_CONFIG",
    "with_retry",
    # health monitor
    "PhiAccrualMonitor",
    "HealthMonitor",
    "HealthMonitorConfig",
    "PeerHealthConfig",
    "PeerHealthStatus",
    "HealthStatus",
    "create_health_monitor_from_config",
]
