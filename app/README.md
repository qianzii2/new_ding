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
asyncio.run(app.run())
```

## App 构造参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `use_topic_router` | `True` | 自动装 TopicRouterPillar |
| `use_rate_limit` | `True` | 自动装 SlidingWindowRateLimiter |
| `rate_limit_kind` | `"sliding_window"` | 限流类型 |
| `rate_limit_max_per_minute` | 30 | 每分钟最大消息数 |
| `use_idempotency` | `True` | 幂等去重 |
| `use_resilience` | `True` | 启用熔断 + 重试 |
| `use_health_monitor` | `False` | 启用 Phi Accrual 健康监控 |
| `hop_limit` | 5 | 消息递归深度上限 |

## AppLifecycle 状态机

| 状态 | 说明 |
| --- | --- |
| `STOPPED` | App 未启动或已完全停止 |
| `STARTING` | 启动过程中 |
| `READY` | 运行中，接受消息 |
| `STOPPING` | 停止过程中 |

## App 实例方法

```python
app.register_source(source)          # Source 实例
app.register_peer(peer)              # Peer 实例
app.register_handler(handler_fn)     # @handler 装饰的函数
app.register_dep(**deps)             # 依赖注入
app.register_dep_force(**deps)      # 强制覆盖
app.install_pillar(**pillars)        # 手动装入 Pillar
app.validate_configuration()         # 启动前校验
```

## dispatch 流程

```
dispatch(env)
  1. hop_count 校验
  2. 幂等跳过
  3. trace.begin(env)
  4. Guard pillar check (限流)
  5. HandlerGroup.collect_intents
  6. 发布 IntentRaised 事件
  7. apply_intents (fan-out)
  8. 发布 MessageDelivered 事件
  9. trace.end
```

## 公共 API

```python
from app import (
    App, AppLifecycle, AppConfig,
    AuditConfig, LoggingConfig, PillarsConfig, ResilienceConfig,
    ConfigLoadError,
    CommandRaised, HandlerFailed, IntentRaised, MessageDelivered, AuditLogRaised,
    StubSource, apply_intents,
)
```

## 惰性导出

以下符号通过惰性导入提供，避免仅导入 App 时加载 SDK：

```python
# 需要时导入
from app import BotInstance  # 或从 corepkg.runtime.peer 导入
```
