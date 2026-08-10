# pillars — 默认 Pillar 实现

> **稳定性：★★☆**（中等）

## 模块说明

| 文件 | 说明 |
| --- | --- |
| `rate_limit.py` | `SlidingWindowRateLimiter`（基于 corecore） |
| `token_bucket.py` | `TokenBucketRateLimiter`（基于 corecore） |
| `otel_trace.py` | `OTelTracePillar`（OpenTelemetry） |
| `json_trace.py` | JSONL 结构化日志处理器（get_structured_logger / setup_json_logging / with_context） |
| `topic_router.py` | `TopicRouterPillar`（语义话题预筛） |

## SlidingWindowRateLimiter

滑动窗口限流器：

```python
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

guard = SlidingWindowRateLimiter(max_per_minute=30)
ok, reason = guard.check(envelope)
```

## TokenBucketRateLimiter

令牌桶限流器：

```python
from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter

limiter = TokenBucketRateLimiter(rate=0.5, capacity=30)
ok, reason = limiter.check(envelope)
```

## OTelTracePillar

OpenTelemetry 全链路追踪：

```python
from corepkg.crosscutting.pillars.otel_trace import OTelTracePillar

trace = OTelTracePillar(service_name="new_ding", otlp_endpoint="http://otel:4317")
```

## json_trace

JSONL 结构化日志：

```python
from corepkg.crosscutting.pillars.json_trace import (
    get_structured_logger, setup_json_logging, with_context
)

# 结构化日志
logger = get_structured_logger("my_module", trace_id="abc")
logger.info("发送成功", extra={"extra_data": {"target": "bot1"}})

# JSON 日志文件
handler = setup_json_logging(log_dir="logs", filename="app.json")
```

## TopicRouterPillar

基于语义话题的 handler 预筛：

```python
from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
from corepkg.contracts.semantic import topic_from_type

router = TopicRouterPillar()
handlers = router.resolve(topic_from_type("order.query"))
```

## 公共 API

```python
from corepkg.crosscutting.pillars import (
    SlidingWindowRateLimiter, TokenBucketRateLimiter,
    OTelTracePillar, TopicRouterPillar,
    get_structured_logger, setup_json_logging, with_context,
)
```
