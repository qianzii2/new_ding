# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform runtime -- 引擎骨架(handler / matching / sender / event / peer / ...).

承载运行时调度的核心逻辑: 不依赖任何 SDK、不依赖具体适配器实现.

Container(组合根)与 pillar Protocol 在 ``platform.crosscutting`` 下;
import 时通过 ``from corepkg.crosscutting import Container`` 显式声明.
"""

from typing import Any

from corepkg.runtime.event import EventBus
from corepkg.runtime.events import (
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
    PeerDied,
    PeerHealthChanged,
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
from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    HealthStatus,
    PeerHealthConfig,
    PeerHealthStatus,
    PhiAccrualMonitor,
    create_health_monitor_from_config,
)
from corepkg.runtime.idempotency import (
    IdempotencyCache,
    InMemoryIdempotencyCache,
)
from corepkg.runtime.ids import new_envelope_id, new_trace_id
from corepkg.runtime.logging import get_logger
from corepkg.runtime.matching import HOP_LIMIT, HandlerGroup

# ports.py 只导出 MessageChannel, EventStream, Storage, Cache, CrawlerClient
from corepkg.runtime.ports import Cache, CrawlerClient, EventStream, MessageChannel, Storage
from corepkg.runtime.reconnect import ReconnectFSM
from corepkg.runtime.resilience import with_retry
from corepkg.runtime.sender import (
    DEFAULT_RETRY_CONFIG,
    CircuitBreaker,
    CircuitBreakerConfig,
    # resilience
    CircuitBreakerRegistry,
    CircuitOpenError,
    CircuitState,
    NotSupportedForErpError,
    RetryConfig,
    Sender,
    SendResult,
    apply_intents,
)
from corepkg.runtime.source import DispatchFn, Source, StubSink, StubSource
from corepkg.runtime.trace import (
    TraceContext,
    current_trace_id,
    reset_trace_id,
    set_trace_id,
)


def __getattr__(name: str) -> Any:  # pragma: no cover - 延迟加载兼容旧路径
    """延迟 peer 子模块导出,避免 runtime.__init__ 触发 adapters 依赖.

    Args:
        name: 属性名.

    Returns:
        Any: 导出的属性值.

    Raises:
        AttributeError: 属性不存在.
    """
    if name in {"Peer", "PeerRegistry", "BotInstance", "ErpInstance", "DingtalkToken"}:
        from corepkg.runtime import peer as _peer  # ruff:ignore[import-outside-top-level]

        return getattr(_peer, name)
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "HOP_LIMIT",
    "Cache",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    # resilience
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "CircuitState",
    "CrawlerClient",
    "DispatchFn",
    "EventBus",
    "EventStream",
    "HandlerFailed",
    "HandlerGroup",
    "HandlerOutcome",
    "HandlerSpec",
    "HealthMonitor",
    "HealthMonitorConfig",
    "HealthStatus",
    "IdempotencyCache",
    "InMemoryIdempotencyCache",
    "IntentRaised",
    "MessageChannel",
    "MessageDelivered",
    "NotSupportedForErpError",
    "PeerDied",
    "PeerHealthChanged",
    "PeerHealthConfig",
    "PeerHealthStatus",
    "PeerRestarted",
    # health monitor
    "PhiAccrualMonitor",
    "ReconnectFSM",
    "RetryConfig",
    "SendResult",
    "Sender",
    "Source",
    "Storage",
    "StubSink",
    "StubSource",
    "TraceContext",
    "apply_intents",
    "call_handler",
    "create_health_monitor_from_config",
    "current_trace_id",
    "get_logger",
    "handler",
    "new_envelope_id",
    "new_trace_id",
    "reset_trace_id",
    "set_trace_id",
    "spec_from",
    "validate_signature",
    "with_retry",
]
