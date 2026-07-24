# corepkg — 平台抽象层

> **原则：不动代码。** 所有 PR 修改只进 `features/` / `app/`；`corepkg/` 任何改动必须经由架构委员会 review。

## 子模块

| 目录 | 说明 | 稳定性 |
| --- | --- | --- |
| `contracts/` | 纯数据结构（msgspec.Struct + Protocol），无副作用 | ★★★ |
| `runtime/` | 运行时抽象（EventBus / Peer / Source / Handler / Sender / Matching），不含 SDK | ★★★ |
| `crosscutting/` | 横切关注点 — Pillar + Container | ★★☆ |
| `orchestration/` | Saga / Process Manager | ★★☆ |

## contracts/ — 纯数据结构

```
envelope.py     Envelope, MsgKind, SourceKind, SourceRef, Target
semantic.py    SemanticTopic, TopicRegistry, topic_from_type(), topic_from_event()
rule.py        Rule (Protocol) + SourceRule / MsgKindRule / TypeRule / RegexRule / KeywordRule / AllRule / AnyRule
intent.py      Intent, SendText(), SendImage(), SendFile(), AuditLog(), Remember(), RaiseCommand()
commands.py    Command (Protocol), CancelOrder, SwapOnCall, CommandBus, CommandRaised 事件
```

**设计约束**：禁止从 `contracts/` 导入带 IO / 网络 / 日志副作用的模块。不得在 `contracts/` 子包内 `import corepkg.runtime`。

## runtime/ — 运行时

```
logging.py      get_logger() — 统一日志，trace_id 自动注入
trace.py        TraceContext, current_trace_id(), set_trace_id(), reset_trace_id()
event.py        EventBus — subscribe / publish / dispatch
peer.py         Peer (ABC) + PeerRegistry; BotInstance/ErpInstance/DingtalkToken lazy 加载
source.py       Source (ABC) + StubSource / StubSink
handler.py      @handler 装饰器 + HandlerSpec + call_handler()
sender.py        Sender + apply_intents()
matching.py      HandlerGroup — collect_intents() + dispatch()
idempotency.py  InMemoryIdempotencyCache
reconnect.py    ReconnectFSM — anyio WebSocket 重连
ports.py        MatchPillar / DispatchPillar / SendPillar / TracePillar /
                GuardPillar / AuditPillar / MessageChannel / EventStream /
                CrawlerClient / Storage / Cache (Protocol)
```

**设计约束**：`runtime/` 不依赖 `adapters/` / `features/`；只通过 Protocol 与外部交互。

## crosscutting/ — 横切关注点

```
pillar.py       6 个 Pillar Protocol + Container 组合根
trace_store.py  DispatchTrace + TraceStore — 进程内 trace 落盘 logs/traces/
router.py       IntentClassifier (Protocol) + RegexClassifier + LLMRouterStub
plugin.py       PluginManifest + load_plugin() + install_plugin()
pillars/        默认 pillar 实现
  topic_router.py  TopicRouterPillar — topic 预筛
  rate_limit.py   SlidingWindowRateLimiter
  otel_trace.py  OTelTracePillar — OpenTelemetry span
```

## orchestration/ — Saga

```
step.py          Step — 状态机 PENDING→RUNNING→DONE→COMPENSATED
workflow.py      @workflow 装饰器（复用 TopicRegistry）
saga.py         Saga — 编排器，SagaStatus，逆序补偿
compensation.py  compensation_order() 工具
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
)
```

## 依赖

| 库 | 用途 |
| --- | --- |
| `msgspec` | Struct 定义、消息序列化 |
| `anyio` | 异步 I/O、WebSocket 重连 |
| `aiohttp` | HTTP 客户端（健康监控） |
| `opentelemetry-api` / `opentelemetry-sdk` | 链路追踪 |

**标准库**：asyncio, threading, enum, json, re, pathlib, dataclasses, logging, abc, typing, collections, contextvars 等。
