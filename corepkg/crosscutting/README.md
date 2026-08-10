# crosscutting — 横切关注点

> **稳定性：★★☆**（中等）

## 模块结构

```
crosscutting/
├── pillar.py          Pillar Protocol + Container 组合根
├── router.py          IntentClassifier + RegexClassifier
├── plugin.py         PluginManifest + load_plugin() + install_plugin()
├── trace_store.py    DispatchTrace + TraceStore
└── pillars/
    ├── rate_limit.py      SlidingWindowRateLimiter（基于 corecore）
    ├── token_bucket.py    TokenBucketRateLimiter（基于 corecore）
    ├── otel_trace.py      OTelTracePillar（OpenTelemetry）
    ├── json_trace.py      JSONL 结构化日志处理器
    └── topic_router.py    TopicRouterPillar（语义话题预筛）
```

## Pillar 类型

| Pillar | 说明 |
| --- | --- |
| `TracePillar` | 全链路追踪 |
| `GuardPillar` | 鉴权/限流/敏感词过滤 |
| `TopicRouterPillar` | 语义话题预筛 |
| `AuditPillar` | 审计日志订阅 |
| `WorkflowPillar` | Saga 流程入口 |

## Container

所有 Pillar 的组合根：

```python
from corepkg.crosscutting import Container

container = Container()
container.install(
    trace=OTelTracePillar(),
    guard=SlidingWindowRateLimiter(max_per_minute=30),
)
```

## 公共 API

```python
from corepkg.crosscutting import (
    Container, TracePillar, GuardPillar, AuditPillar,
    TopicRouterPillar, WorkflowPillar, AutoInjectable, PillarContext,
    RegexClassifier, IntentClassifier, ClassifierFn,
    PluginManifest, load_plugin, install_plugin,
    DispatchTrace, TraceStore,
)

from corepkg.crosscutting.pillars import (
    SlidingWindowRateLimiter, TokenBucketRateLimiter,
    OTelTracePillar, TopicRouterPillar,
)
```
