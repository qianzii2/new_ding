# app — 应用容器

> **App 是装配入口。** 所有的 source、peer、handler、dep 都通过 App 注册，由 App 驱动 `dispatch` 全链路。

## 快速开始

```python
from app import App

app = App()
app.register_source(your_source)
app.register_peer(your_peer)
app.register_handler(your_handler)
app.register_dep(order_usecase=OrderUseCase(InMemoryOrderRepository()))

# 或从 YAML 装配
app = App.from_yaml("configs/app.yaml")

asyncio.run(app.run())   # 阻塞直到 SIGINT/SIGTERM
```

## 公共 API

```python
from app import (
    App,
    StubSource,
    HandlerFailed, IntentRaised, MessageDelivered,
)
```

### App 构造参数

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `use_topic_router` | bool | `True` | 自动装 TopicRouterPillar |
| `use_yaml_schema_validation` | bool | `True` | YAML 走 Pydantic 校验；`False` 退回 dict 解析 |
| `use_rate_limit` | bool | `True` | 自动装 SlidingWindowRateLimiter |
| `rate_limit_max_per_minute` | int | 30 | 每分钟最大消息数 |
| `use_otel_trace` | bool | `True` | 自动装 OTelTracePillar |
| `otel_service_name` | str | `"new_ding"` | OTel 服务名 |
| `otlp_endpoint` | str | `None` | OTLP 端点（`None` = 不上报） |
| `use_idempotency` | bool | `True` | 幂等去重 |
| `use_anyio` | bool | `False` | Source 走 anyio（未来 v9 默认 `True`） |
| `use_router_hook` | bool | `False` | 装 RegexClassifier 作为 IntentClassifier |
| `router_threshold` | float | 0.7 | classifier 置信度阈值 |

### App 实例方法

```python
app.register_source(source)        # Source 实例
app.register_peer(peer)            # Peer 实例（BotInstance / ErpInstance）
app.register_handler(handler_fn)   # @handler 装饰的函数
app.register_dep(**deps)           # 依赖注入，key=名，value=实例
app.install_pillar(**pillars)     # 手动装入 Pillar（trace/guard/audit 等）
app.install_command(cmd_type, handler_fn)  # 注册 Command handler
```

### App.from_yaml()

```python
app = App.from_yaml("configs/app.yaml")
```

`configs/app.yaml` 格式：

```yaml
app:
  peers:
    - kind: bot
      name: default
      app_key: xxx
      app_secret: xxx
      robot_code: xxx
      conversation_windows:
        default: open_id
      webhooks:
        default: https://your.webhook/hook
  sources:
    - kind: tick
      name: tick
      ticks:
        - id: ticker
          at: "08:30"
          env_type: tick.fire
  handler_modules:
    - features.schedule.handlers.urgent
    - features.order.handlers.query
  deps:
    - name: order_usecase
      factory: app.factories.make_order_usecase
    - name: schedule_usecase
      factory: app.factories.make_schedule_usecase
  pillars:
    topic_router:
      enabled: true
    rate_limit:
      max_per_minute: 30
  plugins:
    - /path/to/plugin_a/manifest.json
```

### App.from_yaml() 失败时的清晰错误

```python
from app import App
from app.config_loader import ConfigLoadError

try:
    app = App.from_yaml("configs/app.yaml")
except ConfigLoadError as e:
    print(e)
    # 输出示例：
    # 配置加载失败: configs/app.yaml
    #   peers.0.app_key: Field required (missing)
    #   sources.0.kind: Field required (missing)
```

## dispatch 流程（App 内部）

```
dispatch(env)
  1. 幂等跳过（idempotency cache）
  2. OTel trace begin / TraceStore.begin
  3. Guard pillar check
  4. HandlerGroup.collect_intents
     - TopicRouterPillar 预筛（可选）
     - WorkflowPillar 路由（is_workflow spec）
     - RegexClassifier 补全 topic（use_router_hook）
     - 逐 handler 执行
  5. RaiseCommand Intent → CommandBus.dispatch → 合并返回 Intent
  6. apply_intents（fan-out 到各 Peer）
  7. EventBus 发布 IntentRaised / MessageDelivered
  8. OTel trace end
```

## 事件订阅

```python
from app import App, IntentRaised, MessageDelivered

app = App()
app.bus.subscribe(IntentRaised, lambda e: print(f"Intent: {e.intent}"))
```

## 组件重导出

`app/__init__.py` re-export 以下公共符号：

```python
# 容器 & 事件
App, HandlerFailed, IntentRaised, MessageDelivered, CommandRaised, ConfigLoadError

# 契约
Envelope, MsgKind, SourceKind, SourceRef, Target
HandlerSpec, handler, spec_from
Intent, SendText, SendImage, SendFile, AuditLog, Remember, RaiseCommand
SemanticTopic, IntentAction, EventAction, topic_from_type, TopicRegistry
AllRule, AnyRule, KeywordRule, RegexRule, MsgKindRule, SourceRule, TypeRule, Rule
Command, CancelOrder, SwapOnCall, CommandBus

# 运行时
HOP_LIMIT, Peer, PeerRegistry
SendResult, Sender, apply_intents
Container, AuditPillar, GuardPillar, TracePillar, DispatchPillar, MatchPillar, SendPillar
Source, StubSource, StubSink
DispatchTrace, TraceStore

# 横切关注点
IntentClassifier, RegexClassifier, LLMRouterStub
PluginManifest, load_plugin, install_plugin
TopicRouterPillar, WorkflowPillar, SlidingWindowRateLimiter, OTelTracePillar
```
