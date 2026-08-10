# runtime — 运行时核心

> **稳定性：★★★**（最高）

运行时抽象，不依赖外部 SDK，只通过 Protocol 与外部交互。

## 文件说明

| 文件 | 说明 |
| --- | --- |
| `handler.py` | `@handler` 装饰器、`HandlerSpec`、`call_handler()`、`spec_from()`、`validate_signature()` |
| `matching.py` | `HandlerGroup`（按 priority 调度 handler）、`HOP_LIMIT` |
| `sender.py` | `Sender`（消息发送）、`apply_intents()`（Intent fan-out）、`CircuitBreaker`/`CircuitBreakerRegistry` |
| `event.py` | `EventBus`（进程内事件总线）、`Subscription` |
| `events.py` | D1 事件：`HandlerFailed`、`IntentRaised`、`MessageDelivered`、`PeerDied`、`PeerHealthChanged`、`PeerRestarted`、`AuditLogRaised` |
| `peer.py` | `Peer` ABC、`PeerRegistry`、`BotInstance`、`ErpInstance`、`DingtalkToken`（懒加载） |
| `source.py` | `Source` ABC、`StubSource`、`StubSink`、`DispatchFn` |
| `ports.py` | `MessageChannel`、`EventStream`、`Storage`、`Cache`、`CrawlerClient` |
| `resilience.py` | `with_retry`（重试包装器） |
| `idempotency.py` | `IdempotencyStore`、`InMemoryIdempotencyCache`（基于 corecore） |
| `reconnect.py` | `ReconnectFSM`（WebSocket 重连状态机） |
| `health_monitor.py` | `HealthMonitor`（Phi Accrual）、`HealthStatus`、`PeerHealthStatus`、`PhiAccrualMonitor` |
| `trace.py` | `TraceContext`（trace_id 上下文） |
| `logging.py` | `get_logger()`（统一日志） |
| `ids.py` | `new_envelope_id()`、`new_trace_id()` |

## 公共 API

```python
from corepkg.runtime import (
    # Handler
    handler, HandlerSpec, HandlerGroup, HandlerOutcome,
    call_handler, spec_from, validate_signature,
    HOP_LIMIT,
    # Event
    EventBus, Subscription,
    HandlerFailed, IntentRaised, MessageDelivered, PeerDied,
    PeerHealthChanged, PeerRestarted, AuditLogRaised,
    # Peer
    Peer, PeerRegistry, BotInstance, ErpInstance, DingtalkToken,
    # Source
    Source, StubSource, StubSink, DispatchFn,
    # Sender
    Sender, SendResult, apply_intents,
    CircuitBreaker, CircuitBreakerConfig, CircuitBreakerRegistry,
    CircuitOpenError, RetryConfig, DEFAULT_RETRY_CONFIG, with_retry,
    NotSupportedForErpError,
    # Resilience
    IdempotencyCache, InMemoryIdempotencyCache,
    # Health
    HealthMonitor, HealthMonitorConfig, HealthStatus,
    PeerHealthConfig, PeerHealthStatus, PhiAccrualMonitor,
    create_health_monitor_from_config,
    # Utils
    ReconnectFSM, TraceContext, get_logger,
    new_envelope_id, new_trace_id,
    current_trace_id, set_trace_id, reset_trace_id,
    # Protocol
    MessageChannel, EventStream, Storage, Cache, CrawlerClient,
)
```
