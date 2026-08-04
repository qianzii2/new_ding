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
    ├── rate_limit.py       # SlidingWindowRateLimiter（直接基于 corecore，无 Python 回退）
    ├── token_bucket.py     # TokenBucketRateLimiter（直接基于 corecore，无 Python 回退）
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

### PillarContext 自动注入

Container 支持通过 `PillarContext` 自动向 Pillar 注入上下文：

```python
from corepkg.crosscutting.pillar import PillarContext, AutoInjectable


class MyPillar(AutoInjectable):
    def inject_context(self, ctx: PillarContext) -> None:
        self.bus = ctx.bus
        self.peers = ctx.peers
        self.deps = ctx.deps
        self.trace = ctx.trace


container.install(my_pillar=MyPillar())  # 自动注入
```

- `inject_context` 在 `register` 之前调用
- 不实现 `AutoInjectable` 的 Pillar 仍可正常工作

## 插件机制

```python
from corepkg.crosscutting.plugin import PluginManifest, load_plugin, install_plugin

manifest = PluginManifest(name="my_plugin", version="1.0.0")
plugin = load_plugin("path/to/plugin")
install_plugin(plugin)
```

## 默认 Pillar 实现

### 限流器

项目提供两种限流算法：

**SlidingWindowRateLimiter（滑动窗口）**：
```python
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

limiter = SlidingWindowRateLimiter(max_per_minute=30)
ok, reason = limiter.check(envelope)
```

**TokenBucketRateLimiter（令牌桶）**：
```python
from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter

limiter = TokenBucketRateLimiter(rate=0.5, capacity=30)
ok, reason = limiter.check(envelope)
```

两个限流器都直接基于 `corecore`（必选 Rust 依赖），**没有 Python 回退**。corecore 未编译时 `SlidingWindowRateLimiter` / `TokenBucketRateLimiter` 会抛 `RuntimeError`。

### OTelTracePillar

OpenTelemetry 链路追踪：

```python
from corepkg.crosscutting import OTelTracePillar

trace_pillar = OTelTracePillar(service_name="new_ding")
```

### TopicRouterPillar

语义话题路由：

```python
# TopicRouterPillar Protocol（用于类型标注和 container.install）
from corepkg.crosscutting import TopicRouterPillar

# 默认实现（用于实例化）
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar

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
