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

asyncio.run(app.run())  # 阻塞直到 SIGINT/SIGTERM
```

## 公共 API（`from app import ...` 真实可拿到）

```python
from app import (
    App,  # 应用容器
    AppLifecycle,  # 生命周期状态枚举
    CommandRaised,  # 命令触发事件(从 corepkg.contracts.commands 转发)
    ConfigLoadError,  # YAML 校验失败的清晰错误
    HandlerFailed,  # handler 抛异常时由 corepkg 发布
    IntentRaised,  # 每个 Intent 进入 fan-out 前发布
    MessageDelivered,  # 每个有 target 的 Intent 实际送达后发布
    PeerDied,  # 对端死亡事件
    StubSource,  # 测试用 Source
    apply_intents,  # 内部 fan-out 实现(暴露用于 hot-swap 测试)
    BotInstance,  # 钉钉 Bot 对端(惰性加载)
)
```

> `App` 实例的注册 API（`register_source / register_peer / register_handler / register_dep / install_pillar / install_command`）见下节。
>
> `Envelope / Intent / Rule / Handler / Pillar / Container` 等底层契约请直接 `from corepkg...` 引入，不在 `app` 门面再 re-export，避免 `app.__init__` 变成巨型转出口。

### App 构造参数

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `use_topic_router` | bool | `True` | 自动装 TopicRouterPillar |
| `use_rate_limit` | bool | `True` | 自动装 SlidingWindowRateLimiter |
| `rate_limit_kind` | str | `"sliding_window"` | 限流类型：sliding_window / token_bucket |
| `rate_limit_max_per_minute` | int | 30 | 每分钟最大消息数 |
| `use_otel_trace` | bool | `True` | 自动装 OTelTracePillar |
| `otel_service_name` | str | `"new_ding"` | OTel 服务名 |
| `otlp_endpoint` | str | `None` | OTLP 端点（`None` = 不上报） |
| `use_idempotency` | bool | `True` | 幂等去重 |
| `use_anyio` | bool | `False` | Source 走 anyio（未来 v9 默认 `True`） |
| `use_router_hook` | bool | `False` | 装 RegexClassifier 作为 IntentClassifier |
| `router_threshold` | float | 0.7 | classifier 置信度阈值 |
| `use_resilience` | bool | `True` | 启用熔断 + 重试 |
| `circuit_failure_threshold` | int | 5 | 熔断触发失败次数 |
| `circuit_recovery_timeout` | float | 30.0 | 熔断恢复探测间隔(秒) |
| `retry_max_attempts` | int | 3 | 最大重试次数 |
| `retry_base_delay` | float | 1.0 | 重试基础退避(秒) |
| `use_health_monitor` | bool | `False` | 启用 Phi Accrual 健康监控 |
| `health_config` | HealthMonitorConfig | `None` | 健康监控配置 |
| `health_peers` | list[PeerHealthConfig] | `None` | 对端健康检查配置 |
| `hop_limit` | int | 5 | 消息递归深度上限(防循环路由) |

### AppLifecycle 状态机

| 状态 | 说明 |
| --- | --- |
| `STOPPED` | App 未启动或已完全停止 |
| `STARTING` | 启动过程中 |
| `READY` | 运行中，接受消息 |
| `STOPPING` | 停止过程中 |

### App 实例方法

```python
app.register_source(source)  # Source 实例
app.register_peer(peer)  # Peer 实例（BotInstance / ErpInstance）
app.register_handler(handler_fn)  # @handler 装饰的函数
app.register_dep(**deps)  # 依赖注入，key=名，value=实例
app.register_dep_force(**deps)  # 强制覆盖已存在的 dep
app.install_pillar(**pillars)  # 手动装入 Pillar（trace/guard/audit 等）
app.install_command(cmd_type, handler_fn)  # 注册 Command handler
app.validate_configuration()  # 启动前校验 handler 依赖
app.configure_health_monitor(config, peers)  # 运行时配置健康监控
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
  handlers:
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
    serialization:
      storage_format: json
  plugins:
    - /path/to/plugin_a/manifest.json
  health_monitor:
    enabled: true
    self_node_id: "middleware"
    health_port: 8081
    phi_threshold: 8.0
    check_interval: 5.0
    peers:
      - name: erp_primary
        host: "192.168.1.101"
        health_port: 8080
        restart_command: "ssh user@192.168.1.101 'systemctl restart erp-service'"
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
  1. hop_count 校验(> hop_limit 直接丢弃)
  2. 幂等跳过(idempotency cache.claim)
  3. trace.begin(env)   (OTel / TraceStore)
  4. Guard pillar check(可选, 限流/敏感词)
  5. HandlerGroup.collect_intents
     - TopicRouterPillar 预筛(可选)
     - WorkflowPillar 路由(is_workflow spec)
     - RegexClassifier 补全 topic(use_router_hook)
     - 逐 handler 执行
     → trace.record(kind="intent", intent=_dump(intents))
  6. 发布 IntentRaised 事件(原始 Intent, 含 raise_command)
  7. RaiseCommand Intent → CommandBus.dispatch
     → CommandRaised 事件
     → 发布 IntentRaised 事件(CommandBus 派生 Intent, 保持对称)
  8. apply_intents(fan-out, 熔断+重试)
     → trace.record(kind="send_result", ...)
  9. 发布 MessageDelivered 事件(仅 target 不为空的 Intent)
 10. trace.end / 幂等缓存 complete
```

## 事件订阅

```python
from app import App, IntentRaised, MessageDelivered

app = App()
app.bus.subscribe(IntentRaised, lambda e: print(f"Intent: {e.intent}"))
```

## 底层符号怎么引入

`app` 包只 re-export 容器 + 事件门面；其它契约 / 横切 / 运行时符号请按职责从 `corepkg` 直接导入：

| 想要的东西 | 引入路径 |
| --- | --- |
| 消息契约（Envelope / Intent / Rule / Target / SourceRef / MsgKind / SourceKind） | `corepkg.contracts.*` |
| Handler 抽象（HandlerSpec / handler / spec_from） | `corepkg.runtime.handler` |
| 运行时（EventBus / Peer / PeerRegistry / Sender / SendResult / apply_intents / TraceStore / Source / StubSource / StubSink / HOP_LIMIT / TraceContext） | `corepkg.runtime.*` |
| 容器与 Pillar（Container / AuditPillar / TopicRouterPillar / ...） | `corepkg.crosscutting.*` |
| 事件类型（HandlerFailed / IntentRaised / MessageDelivered / PeerDied / PeerRestarted / PeerHealthChanged） | `corepkg.runtime.events` |
| 配置 Schema（AppConfig / RootConfig / PeerSpec / ...） | `app.schemas` |
| 装配器（load_app_from_yaml / ConfigLoadError） | `app.config_loader` / `app.errors` |

## 依赖

| 库 | 用途 |
| --- | --- |
| `pydantic` | YAML 配置 schema 校验（`schemas.py` / `config_loader.py`） |
| `PyYAML` | YAML 文件解析（`yaml.safe_load`） |
| `msgspec` | Intent / Envelope 等数据结构序列化（继承自 corepkg） |
| `anyio` | 异步 I/O 调度（App 可选启用 `use_anyio=True`） |
| `aiohttp` | 健康检查 HTTP 探针（继承自 corepkg） |
| `opentelemetry-api` / `opentelemetry-sdk` | OTel trace 上报与 span 管理（继承自 corepkg） |

**标准库**：asyncio, importlib, os, signal, sys, re, pathlib, typing, dataclasses, logging, enum, json, abc, collections, contextvars 等。
