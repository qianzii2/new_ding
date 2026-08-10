# Corecore 源码

本目录包含 `corecore` 扩展模块的 Rust 源码。

## 目录结构

```
src/
├── lib.rs                # PyO3 模块入口
├── rule_engine.rs        # AC 自动机 + LRU 规则匹配
├── handler_matcher.rs    # 高性能 handler 匹配
├── idempotency.rs        # parking_lot + DashMap 幂等存储
├── rate_limiter.rs       # 滑动窗口限流器
├── token_bucket.rs       # 令牌桶限流器
├── circuit_breaker.rs    # 异步熔断器（tokio 状态机）
├── envelope.rs          # serde_json 序列化
├── envelope_builder.rs   # Envelope 构建器
├── flatbuffers_serde.rs  # FlatBuffers 可选序列化
├── intent_orchestrator.rs # Intent 编排
├── trace_serde.rs        # Trace 序列化
├── ttl_cache.rs         # LRU + TTL 缓存
├── envelope.fbs         # FlatBuffers schema
└── utils/
    ├── mod.rs            # 工具模块统一导出
    ├── lru.rs            # LRU 缓存
    └── time.rs           # 时间工具（单调时钟）
```

## 模块概览

### rule_engine.rs

高性能规则匹配引擎，Aho-Corasick 自动机 + LRU 缓存。

```python
from corecore import RuleEngine

engine = RuleEngine(cache_capacity=10000)
engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
results = engine.match_batch(["我要取消订单"], ["type1"])
```

### handler_matcher.rs

高性能 handler 匹配。

### idempotency.rs

基于 `parking_lot` 与 `DashMap` 的线程安全幂等存储。

```python
from corepkg.runtime.idempotency import create_idempotency_store

store = create_idempotency_store(max_size=10000, ttl_seconds=3600)
claimed = store.claim("unique-key")
if claimed.claimed:
    try:
        ...
    finally:
        store.complete("unique-key", claimed.generation)
```

### rate_limiter.rs

O(1) 滑动窗口限流器。

```python
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

guard = SlidingWindowRateLimiter(max_per_minute=30)
ok, reason = guard.check(envelope)
```

### token_bucket.rs

令牌桶限流器。

```python
from corepkg.crosscutting.pillars.token_bucket import TokenBucketRateLimiter

limiter = TokenBucketRateLimiter(rate=0.5, capacity=30)
ok, reason = limiter.check(envelope)
```

### circuit_breaker.rs

基于 tokio 的异步熔断器。

```python
from corepkg.runtime.resilience import CircuitBreaker

breaker = CircuitBreaker(name="dingtalk")
```

### envelope.rs

serde_json 序列化。

### envelope_builder.rs

Envelope 构建器。

### flatbuffers_serde.rs

FlatBuffers 可选序列化。

### intent_orchestrator.rs

Intent 编排。

### trace_serde.rs

Trace 序列化。

### ttl_cache.rs

O(1) LRU + 懒过期缓存。

## 性能数据

| 测试项 | 吞吐量 |
| --- | --- |
| RuleEngine 单次匹配 | ~250,000 ops/s |
| RuleEngine 批量匹配 | ~2,600 ops/s |
| IdempotencyStore 批量 | ~3,000 ops/s |
| RateLimiter 批量检查 | ~3,300 ops/s |

## 构建

```bash
cd corecore

# 开发构建
maturin develop

# 发布构建
maturin develop --release

# Rust 测试
cargo test --release

# 启用 FlatBuffers
cargo build --features flatbuffers
```
