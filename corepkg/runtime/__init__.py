# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Platform runtime -- 引擎骨架(handler / matching / sender / event / peer / ...).

承载运行时调度的核心逻辑: 不依赖任何 SDK,不依赖具体适配器实现.

Container(组合根)与 pillar Protocol 在 ``platform.crosscutting`` 下;
import 时通过 ``from corepkg.crosscutting import Container`` 显式声明.

B.2 重构: 新增 has_capability (capabilities.py).
B.4 重构: dingtalk_bot 拆包, 通过 _base.py 引用.
"""

from typing import Any

from corepkg.runtime.capabilities import has_capability
from corepkg.runtime.event import EventBus, Subscription
from corepkg.runtime.events import (
    AuditLogRaised,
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

# ports.py 只导出 CoreChannel, EventStream, Storage, Cache, CrawlerClient
from corepkg.runtime.ports import Cache, CoreChannel, CrawlerClient, EventStream, Storage
from corepkg.runtime.reconnect import ReconnectFSM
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


def __getattr__(name: str) -> Any:  # pragma: no cover - 延迟加载兼容旧路径
    """延迟 peer 子模块导出, 避免 runtime.__init__ 触发 adapters 依赖.

    仅导出平台层注册表 (PeerRegistry / BotInstanceRegistry); SDK 类
    (BotInstance / ErpInstance / DingtalkToken) 由 adapters.messaging 与 app 层
    re-export, 不再经 corepkg 转发.

    Args:
        name: 属性名.

    Returns:
        Any: 导出的属性值.

    Raises:
        AttributeError: 属性不存在.
    """
    if name in {"BotInstanceRegistry", "PeerRegistry"}:
        from corepkg.runtime import peer as _peer

        return getattr(_peer, name)
    msg = f"模块 {__name__!r} 没有属性 {name!r}"
    raise AttributeError(msg)


__all__ = [
    "DEFAULT_RETRY_CONFIG",
    "HOP_LIMIT",
    # capabilities (B.2)
    "has_capability",
    "AuditLogRaised",
    "BotInstanceRegistry",  # noqa: F822  (经模块级 __getattr__ 延迟导出, ruff 静态检测不到)
    "Cache",
    "CircuitBreaker",
    "CircuitBreakerConfig",
    "CircuitBreakerRegistry",
    # 健康监控
    "CircuitOpenError",
    "CoreChannel",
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
    "MessageDelivered",
    "NotSupportedForErpError",
    "PeerDied",
    "PeerHealthChanged",
    "PeerHealthConfig",
    "PeerHealthStatus",
    "PeerRestarted",
    # 健康监控
    "PhiAccrualMonitor",
    "ReconnectFSM",
    "RetryConfig",
    "SendResult",
    "Sender",
    "Source",
    "Storage",
    "StubSink",
    "StubSource",
    "Subscription",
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
