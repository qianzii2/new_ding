# corepkg — 平台抽象层

> **原则：不动代码。** 所有 PR 修改只进 `features/` / `app/`；`corepkg/` 任何改动必须经由架构委员会 review。

## 子模块

| 目录 | 说明 | 稳定性 |
| --- | --- | --- |
| `contracts/` | 纯数据结构（msgspec.Struct + Protocol），无副作用 | ★★★ |
| `runtime/` | 运行时抽象（EventBus / Peer / Source / Handler / Sender / Matching），不含 SDK | ★★★ |
| `crosscutting/` | 横切关注点 — Pillar + Container + Router + Plugin | ★★☆ |
| `orchestration/` | Saga / Process Manager / Workflow | ★★☆ |
| `storage/` | 存储适配层（EnvelopeStorageAdapter） | ★★☆ |
| `rules/` | Prolog 知识库（可选依赖） | ★☆☆ |

## contracts/ — 纯数据结构

```
envelope.py              Envelope, MsgKind, SourceKind, SourceRef, Target
envelope_corecore.py     Envelope Rust 后端适配层（JSON / FlatBuffers）
semantic.py              SemanticTopic, TopicRegistry, topic_from_type(), topic_from_event(),
                         EventAction, IntentAction
rule.py                  Rule (Protocol) + SourceRule / MsgKindRule / TypeRule /
                         RegexRule / KeywordRule / AllRule / AnyRule
prolog_rule.py           PrologRule — Prolog 知识规则
prolog_adapter.py        PrologEngine — SWI-Prolog 推理引擎适配器 (可选依赖)
intent.py                Intent, IntentKind + send_text / send_image / send_file /
                         audit_log / remember / raise_command()
commands.py              Command (Protocol), CommandBus, CommandRaised 事件
serialization.py         EnvelopeSerializer, SerializationFormat (JSON / FlatBuffers)
```

**设计约束**：禁止从 `contracts/` 导入带 IO / 网络 / 日志副作用的模块。不得在 `contracts/` 子包内 `import corepkg.runtime`。

## runtime/ — 运行时

```
logging.py              get_logger() — 统一日志，trace_id 自动注入
trace.py                TraceContext, current_trace_id(), set_trace_id(), reset_trace_id()
event.py                EventBus — subscribe / publish / dispatch
events.py               D1 事件: HandlerFailed / IntentRaised / MessageDelivered /
                        PeerDied / PeerHealthChanged / PeerRestarted
peer.py                 Peer (ABC) + PeerRegistry; BotInstance/ErpInstance/DingtalkToken 懒加载
source.py               Source (ABC) + StubSource / StubSink
handler.py              @handler 装饰器 + HandlerSpec + call_handler() + spec_from() + validate_signature()
matching.py             HandlerGroup — collect_intents() + dispatch() + HOP_LIMIT
sender.py               Sender + apply_intents() + CircuitBreaker / CircuitBreakerRegistry +
                        RetryConfig + SendResult + CircuitOpenError / NotSupportedForErpError
resilience.py           CircuitBreaker + with_retry (重试包装器)
resilience_corecore.py  Rust 加速版 CircuitBreaker（自动回退到 resilience.py）
idempotency.py          IdempotencyCache + InMemoryIdempotencyCache
idempotency_corecore.py Rust 加速版 IdempotencyStore（自动回退到 idempotency.py）
reconnect.py            ReconnectFSM — anyio WebSocket 重连状态机
health_monitor.py       HealthMonitor (Phi Accrual) + HealthStatus / PeerHealthStatus +
                        PeerHealthConfig / create_health_monitor_from_config()
ports.py                MessageChannel / EventStream / Storage / Cache / CrawlerClient (Protocol)
ids.py                  new_envelope_id() / new_trace_id()
```

**设计约束**：`runtime/` 不依赖 `adapters/` / `features/`；只通过 Protocol 与外部交互。

## crosscutting/ — 横切关注点

```
pillar.py               10 个 Pillar Protocol + Container 组合根
trace_store.py          DispatchTrace + TraceStore — 进程内 trace 落盘 logs/traces/
router.py               IntentClassifier (Protocol) + RegexClassifier + ClassifierFn
plugin.py               PluginManifest + load_plugin() + install_plugin()
pillars/                默认 pillar 实现
  topic_router.py       TopicRouterPillar — topic 预筛
  rate_limit.py         SlidingWindowRateLimiter — 滑动窗口限流
  rate_limit_corecore.py Rust 加速版（自动回退）
  token_bucket.py       TokenBucketRateLimiter — 令牌桶限流
  token_bucket_corecore.py Rust 加速版（自动回退）
  otel_trace.py         OTelTracePillar — OpenTelemetry span
```

## orchestration/ — Saga

```
step.py                 Step + StepStatus — 状态机 PENDING→RUNNING→DONE→COMPENSATED
workflow.py             @workflow 装饰器 + Workflow (复用 TopicRegistry)
saga.py                Saga — 编排器，SagaStatus，逆序补偿
compensation.py         compensation_order() 工具
```

## storage/ — 存储适配层

```
envelope_storage.py      EnvelopeStorageAdapter — 包装 Storage 协议，自动序列化/反序列化
__init__.py             Storage 协议导出
```

支持配置序列化格式：
- `"json"`: msgspec JSON（默认）
- `"flatbuffers"`: FlatBuffers 二进制（需要 corecore 启用 flatbuffers feature）

## rules/ — Prolog 知识库

```
business.pl             业务规则知识库：意图识别、优先级判断、升级规则等
```

## 公共 API 入口

从 `corepkg` 直接 re-export 常用符号：

```python
from corepkg import (
    Envelope,
    Intent,
    Target,
    HandlerGroup,
    EventBus,
    Peer,
    PeerRegistry,
    HandlerSpec,
    handler,
    Sender,
    apply_intents,
    SemanticTopic,
    TopicRegistry,
    HOP_LIMIT,
)
```

## CUE Schema（配置验证）

```
configs/schema/
└── app.cue          # AppConfig CUE schema，与 app/schemas.py 保持同步
```

使用方式：
```bash
cue eval -c -d AppConfig configs/schema/app.cue
```

## 依赖

| 库 | 用途 |
| --- | --- |
| `msgspec` | Struct 定义、消息序列化 |
| `anyio` | 异步 I/O、WebSocket 重连 |
| `aiohttp` | HTTP 客户端（健康监控、WebSocket） |
| `opentelemetry-api` / `opentelemetry-sdk` | 链路追踪 |

**可选依赖**：

| 库 | 用途 |
| --- | --- |
| `pyswip` | Prolog 推理引擎（需系统安装 SWI-Prolog） |

**标准库**：asyncio, threading, enum, json, re, pathlib, dataclasses, logging, abc, typing, collections, contextvars, math, time 等。
