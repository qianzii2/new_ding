# corepkg — 平台抽象层

> **原则：不动代码。** 所有 PR 修改只进 `features/` / `app/`；`corepkg/` 任何改动必须经架构委员会 review。

## 子模块

| 目录 | 说明 | 稳定性 |
| --- | --- | --- |
| `contracts/` | 纯数据结构（msgspec.Struct + Protocol），无副作用 | ★★★ |
| `runtime/` | 运行时抽象（EventBus / Peer / Source / Handler / Sender / Matching），不含 SDK | ★★★ |
| `crosscutting/` | 横切关注点 — Pillar + Container + Router + Plugin | ★★☆ |
| `orchestration/` | Saga / Workflow 编排 | ★★☆ |
| `storage/` | 存储适配层（EnvelopeStorageAdapter） | ★★☆ |
| `serialization.py` | msgspec 序列化抽象 | ★★★ |
| `_accel/` | 加速层单例 | ★★☆ |

## contracts/ — 纯数据结构

```
envelope.py              Envelope, MsgKind, SourceKind, SourceRef, Target
intent.py               Intent, IntentKind + send_text / send_image / send_file /
                        send_card / send_ding / audit_log / remember / raise_command /
                        query_read_status
rule.py                 Rule (Protocol) + RegexRule / KeywordRule / AllRule / AnyRule /
                        MsgKindRule / SourceRule / TypeRule
semantic.py             SemanticTopic, TopicRegistry, topic_from_type(), topic_from_event()
commands.py             Command (Protocol), CommandBus, CommandRaised, CancelOrder
serialization.py        EnvelopeSerializer, SerializationFormat
prolog_rule.py          PrologRule — Prolog 知识规则
prolog_adapter.py       PrologEngine — SWI-Prolog 推理引擎
acceleration.py          corecore 加速层兼容入口
```

## runtime/ — 运行时

```
handler.py              @handler 装饰器 + HandlerSpec + call_handler() + spec_from()
matching.py             HandlerGroup — collect_intents() + dispatch() + HOP_LIMIT
sender.py               Sender + apply_intents() + CircuitBreaker / CircuitBreakerRegistry
event.py                EventBus — subscribe / publish / dispatch
events.py               事件: HandlerFailed / IntentRaised / MessageDelivered / PeerDied /
                        PeerHealthChanged / PeerRestarted / AuditLogRaised
peer.py                 Peer (ABC) + PeerRegistry; BotInstance/ErpInstance/DingtalkToken 懒加载
source.py               Source (ABC) + StubSource / StubSink
ports.py                MessageChannel / EventStream / Storage / Cache / CrawlerClient (Protocol)
resilience.py           CircuitBreaker（基于 corecore）+ with_retry
idempotency.py          IdempotencyStore（基于 corecore）
reconnect.py            ReconnectFSM — WebSocket 重连状态机
health_monitor.py       HealthMonitor (Phi Accrual) + HealthStatus / PeerHealthStatus
trace.py                TraceContext, current_trace_id(), set_trace_id(), reset_trace_id()
logging.py              get_logger() — 统一日志，trace_id 自动注入
ids.py                  new_envelope_id() / new_trace_id()
```

## crosscutting/ — 横切关注点

```
pillar.py               Pillar Protocol + Container 组合根
router.py              IntentClassifier (Protocol) + RegexClassifier
plugin.py              PluginManifest + load_plugin() + install_plugin()
trace_store.py         DispatchTrace + TraceStore — 进程内 trace
pillars/
  rate_limit.py         SlidingWindowRateLimiter（基于 corecore）
  token_bucket.py       TokenBucketRateLimiter（基于 corecore）
  otel_trace.py         OTelTracePillar — OpenTelemetry span
  json_trace.py         JSONL 格式日志处理器（结构化日志）
  topic_router.py       TopicRouterPillar — topic 预筛
```

## orchestration/ — Saga

```
step.py                 Step + StepStatus — 状态机
workflow.py             @workflow 装饰器 + Workflow
saga.py                 Saga — 编排器，SagaStatus，逆序补偿
compensation.py         compensation_order() 工具
```

## storage/ — 存储适配层

```
envelope_storage.py      EnvelopeStorageAdapter — 包装 Storage 协议
__init__.py             Storage 协议导出
```

## 公共 API 入口

```python
from corepkg import (
    Envelope, Intent, SemanticTopic, Target, TopicRegistry,
    HandlerGroup, EventBus, Peer, PeerRegistry,
    HandlerSpec, Sender, SendResult,
    CircuitBreaker, CircuitBreakerConfig, CircuitBreakerRegistry, CircuitOpenError,
    RetryConfig, apply_intents, handler,
)
```
