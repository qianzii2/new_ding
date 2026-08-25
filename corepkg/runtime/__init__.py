# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform runtime -- 引擎骨架(handler / matching / sender / event / peer / ...).

承载运行时调度的核心逻辑: 不依赖任何 SDK, 不依赖具体适配器实现.
"""

from corepkg.runtime.capabilities import has_capability
from corepkg.runtime.event import EventBus, Subscription
from corepkg.runtime.events import (
    AuditLogRaised,
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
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
from corepkg.runtime.ports import CoreChannel, EventStream
from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
    CircuitOpenError,
    RetryConfig,
    with_retry,
)
from corepkg.runtime.sender import (
    DEFAULT_RETRY_CONFIG,
    NotSupportedForErpError,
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

__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "HOP_LIMIT",
    "has_capability",
    "AuditLogRaised",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    "CircuitOpenError",
    "CoreChannel",
    "DispatchFn",
    "EventBus",
    "EventStream",
    "HandlerFailed",
    "HandlerGroup",
    "HandlerOutcome",
    "HandlerSpec",
    "IdempotencyCache",
    "InMemoryIdempotencyCache",
    "IntentRaised",
    "MessageDelivered",
    "NotSupportedForErpError",
    "RetryConfig",
    "SendResult",
    "Sender",
    "Source",
    "StubSink",
    "StubSource",
    "Subscription",
    "TraceContext",
    "apply_intents",
    "call_handler",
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