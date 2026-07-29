# runtime — 运行时核心

> **稳定性：★★★**（最高）
>
> 运行时抽象，不依赖外部 SDK，只通过 Protocol 与外部交互。

## 模块职责

`runtime/` 定义系统运行时核心组件，包括消息分发、事件总线、消息发送、健康监控等。

## 文件说明

| 文件 | 说明 |
|------|------|
| `handler.py` | `@handler` 装饰器、`HandlerSpec`、`call_handler()`、`spec_from()`、`validate_signature()` |
| `matching.py` | `HandlerGroup`（按 priority 调度 handler）、`HOP_LIMIT` |
| `sender.py` | `Sender`（消息发送）、`apply_intents()`（Intent fan-out）、`CircuitBreaker`/`CircuitBreakerRegistry`/`RetryConfig`/`SendResult` |
| `events.py` | D1 事件类型：`HandlerFailed`、`IntentRaised`、`MessageDelivered`、`PeerDied`、`PeerHealthChanged`、`PeerRestarted` |
| `event.py` | `EventBus`（进程内事件总线） |
| `peer.py` | `Peer` ABC、`PeerRegistry`、`BotInstance`、`ErpInstance`、`DingtalkToken`（懒加载） |
| `source.py` | `Source` ABC、`StubSource`、`StubSink` |
| `ports.py` | 平台无关抽象：`MessageChannel`、`EventStream`、`Storage`、`Cache`、`CrawlerClient` |
| `resilience.py` | `CircuitBreaker`（熔断器）、`with_retry`（重试包装器） |
| `resilience_corecore.py` | Rust 加速版 CircuitBreaker（自动回退到 resilience.py） |
| `health_monitor.py` | `HealthMonitor`（Phi Accrual 故障检测）、`HealthStatus`、`PeerHealthStatus`、`PeerHealthConfig` |
| `idempotency.py` | `IdempotencyCache`、`InMemoryIdempotencyCache` |
| `idempotency_corecore.py` | Rust 加速版 IdempotencyStore（自动回退到 idempotency.py） |
| `reconnect.py` | `ReconnectFSM`（WebSocket 重连状态机） |
| `trace.py` | `TraceContext`（trace_id 上下文管理） |
| `logging.py` | `get_logger()`（统一日志，trace_id 自动注入） |
| `ids.py` | `new_envelope_id()`、`new_trace_id()` |

## 核心概念

### Handler

Handler 是核心业务逻辑单元：

```python
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler


@handler(
    rules=[RegexRule(r"^/订单\s+(\S+)")],
    send_to=[Target(kind="bot", name="default")],
    priority=10,
)
async def order_query(env, send, *, order_usecase):
    order_id = env.match.group(1)
    result = await order_usecase.query(order_id, env.sender_name or "同学")
    return [send_text(result.content)]
```

### EventBus

进程内事件总线：

```python
from corepkg.runtime.event import EventBus

bus = EventBus()
bus.subscribe(HandlerFailed, my_handler)
await bus.publish(HandlerFailed(handler_name="x", error="boom"))
```

### Peer & PeerRegistry

消息发送对端：

```python
from corepkg.runtime.peer import Peer, PeerRegistry

registry = PeerRegistry()
registry.register(my_bot_peer)
peer = registry.get("default")
```

### Resilience

熔断器和重试：

```python
from corepkg.runtime.resilience import CircuitBreaker, with_retry, RetryConfig

breaker = CircuitBreaker(name="dingtalk")
result = await with_retry(
    lambda: peer.send_text("hello"),
    config=RetryConfig(max_attempts=3),
    circuit_breaker=breaker,
)
```

### HealthMonitor

Phi Accrual 健康检查（分布式故障检测）：

```python
from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
    create_health_monitor_from_config,
)

config = HealthMonitorConfig(
    self_node_id="node_1",
    health_port=8080,
    phi_threshold=8.0,
)
peers = [
    PeerHealthConfig(
        name="node_2",
        host="192.168.1.100",
        restart_command="systemctl restart new_ding",
    ),
]
monitor = create_health_monitor_from_config(config, peers)
await monitor.start()
```

## 设计约束

1. **`runtime/` 不依赖 `adapters/` / `features/`**
2. **只通过 Protocol 与外部交互**
3. **不含第三方 SDK 依赖**

## 公共 API

```python
from corepkg.runtime import (
    handler,
    HandlerSpec,
    HandlerGroup,
    call_handler,
    spec_from,
    validate_signature,
    HandlerOutcome,
    EventBus,
    Peer,
    PeerRegistry,
    BotInstance,
    ErpInstance,
    DingtalkToken,
    Source,
    StubSource,
    StubSink,
    Sender,
    apply_intents,
    CircuitBreaker,
    CircuitBreakerRegistry,
    CircuitBreakerConfig,
    RetryConfig,
    SendResult,
    CircuitOpenError,
    NotSupportedForErpError,
    CircuitState,
    DEFAULT_RETRY_CONFIG,
    with_retry,
    TraceContext,
    current_trace_id,
    set_trace_id,
    reset_trace_id,
    get_logger,
    InMemoryIdempotencyCache,
    IdempotencyCache,
    ReconnectFSM,
    HealthMonitor,
    HealthMonitorConfig,
    HealthStatus,
    PeerHealthConfig,
    PeerHealthStatus,
    PhiAccrualMonitor,
    create_health_monitor_from_config,
    MessageChannel,
    EventStream,
    Storage,
    Cache,
    CrawlerClient,
    new_envelope_id,
    new_trace_id,
    HOP_LIMIT,
    # Events
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
    PeerDied,
    PeerHealthChanged,
    PeerRestarted,
)
```
