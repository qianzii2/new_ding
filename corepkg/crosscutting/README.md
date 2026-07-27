# crosscutting — 横切关注点

> **稳定性：★★☆**（中等）
>
> 可插拔横切功能，业务不需要修改核心代码就能添加鉴权、限流、追踪等。

## 模块结构

```
crosscutting/
├── pillar.py           # Pillar 协议定义 + Container 组合根
├── router.py           # IntentClassifier 协议 + RegexClassifier + ClassifierFn
├── plugin.py           # 插件机制
├── trace_store.py      # DispatchTrace + TraceStore（进程内 trace）
└── pillars/            # 默认 Pillar 实现
    ├── rate_limit.py       # SlidingWindowRateLimiter
    ├── otel_trace.py       # OTelTracePillar（OpenTelemetry）
    └── topic_router.py     # TopicRouterPillar
```

## Pillar 体系

Pillar 是横切关注点的可插拔抽象，每个 Pillar 是一个 Protocol + 默认实现。

### Pillar 类型

| Pillar | 协议 | 说明 |
|--------|------|------|
| `TracePillar` | `begin/record/end` | 全链路追踪 |
| `GuardPillar` | `check` | 鉴权/限流/敏感词过滤 |
| `TopicRouterPillar` | `resolve` | 语义话题预筛 |
| `AuditPillar` | `register` | 审计日志订阅 |
| `WorkflowPillar` | `dispatch_workflow` | Saga 流程入口 |
| `MatchPillar` | `find` | handler 预筛 |
| `DispatchPillar` | `before_dispatch/after_dispatch` | dispatch 钩子 |
| `SendPillar` | `before_send/after_send` | send 钩子 |

### Container

`Container` 是所有 Pillar 的组合根：

```python
from corepkg.crosscutting import Container

container = Container()
container.install(
    trace=OTelTracePillar(),
    guard=SlidingWindowRateLimiter(max_per_minute=30),
    topic=TopicRouterPillar(),
)
```

## 插件机制

```python
from corepkg.crosscutting.plugin import PluginManifest, load_plugin, install_plugin

manifest = PluginManifest(name="my_plugin", version="1.0.0")
plugin = load_plugin("path/to/plugin")
install_plugin(plugin)
```

## 默认 Pillar 实现

### SlidingWindowRateLimiter

滑动窗口限流器：

```python
from corepkg.crosscutting import SlidingWindowRateLimiter

limiter = SlidingWindowRateLimiter(max_per_minute=30)
is_allowed = limiter.check("user_123")
```

### OTelTracePillar

OpenTelemetry 链路追踪：

```python
from corepkg.crosscutting import OTelTracePillar

trace_pillar = OTelTracePillar(service_name="new_ding")
```

### TopicRouterPillar

语义话题路由：

```python
from corepkg.crosscutting import TopicRouterPillar

router = TopicRouterPillar()
topic = router.resolve(envelope)
```

## 公共 API

```python
from corepkg.crosscutting import (
    Container,
    TracePillar,
    GuardPillar,
    TopicRouterPillar,
    AuditPillar,
    WorkflowPillar,
    MatchPillar,
    DispatchPillar,
    SendPillar,
    RegexClassifier,
    IntentClassifier,
    ClassifierFn,
    PluginManifest,
    load_plugin,
    install_plugin,
)

from corepkg.crosscutting.pillars import (
    SlidingWindowRateLimiter,
    OTelTracePillar,
    TopicRouterPillar,
)

from corepkg.crosscutting.trace_store import (
    TraceStore,
    DispatchTrace,
)
```
