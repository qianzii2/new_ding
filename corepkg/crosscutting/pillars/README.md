# pillars — 默认 Pillar 实现

> **稳定性：★★☆**（中等）
>
> 横切关注点的默认实现，可替换。

## 模块说明

| 文件 | 说明 |
|------|------|
| `rate_limit.py` | `SlidingWindowRateLimiter`（滑动窗口限流，Python 实现） |
| `rate_limit_corecore.py` | Rust 加速版 SlidingWindowRateLimiter（自动回退） |
| `token_bucket.py` | `TokenBucketRateLimiter`（令牌桶限流，Python 实现） |
| `token_bucket_corecore.py` | Rust 加速版 TokenBucketRateLimiter（自动回退） |
| `otel_trace.py` | `OTelTracePillar`（OpenTelemetry 全链路追踪） |
| `topic_router.py` | `TopicRouterPillar`（基于 SemanticTopic 的 handler 预筛） |

## SlidingWindowRateLimiter

滑动窗口限流器，基于时间戳计数：

```python
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

guard = SlidingWindowRateLimiter(max_per_minute=30)
ok, reason = guard.check(envelope)

if not ok:
    print(f"限流拒绝: {reason}")
```

### 配置

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `max_per_minute` | 30 | 每分钟最大请求数 |

## OTelTracePillar

OpenTelemetry 全链路追踪：

```python
from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar, bootstrap_telemetry

# 初始化（应用启动时调用一次）
bootstrap_telemetry(
    service_name="new_ding",
    otlp_endpoint="http://otel:4317",
)

# 创建 Pillar
trace = OTelTracePillar(
    service_name="new_ding",
    otlp_endpoint="http://otel:4317",
)
```

## TopicRouterPillar

基于语义话题的 handler 预筛：

```python
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.contracts.semantic import topic_from_type

router = TopicRouterPillar()
handlers = router.resolve(topic_from_type("order.query"))

# 返回匹配该 topic 的 handler 列表
# 返回 None 表示该 topic 不参与路由，回退到 Rule 链全匹配
```

### TopicRegistry

Handler 可以订阅特定语义话题：

```python
from corepkg.contracts.semantic import TopicRegistry, topic_from_type

registry = TopicRegistry.instance()
registry.subscribe(topic_from_type("urgent"), urgent_handler)
```

## 公共 API

```python
from corepkg.crosscutting.pillars import (
    SlidingWindowRateLimiter,
    OTelTracePillar,
    TopicRouterPillar,
    bootstrap_telemetry,
    TopicRegistry,
)
```
