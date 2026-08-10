# corecore — Rust 高性能扩展

## 概述

Corecore 以 Rust 实现了 `corepkg` 中若干性能关键模块。**没有 Python 回退**——编译失败时相关模块会直接抛 `RuntimeError`。

## Rust 模块

| 文件 | 说明 |
| --- | --- |
| `rule_engine.rs` | AC 自动机 + LRU 缓存规则匹配 |
| `handler_matcher.rs` | 高性能 handler 匹配 |
| `idempotency.rs` | parking_lot + DashMap 线程安全存储 |
| `rate_limiter.rs` | 滑动窗口限流器 |
| `token_bucket.rs` | 令牌桶限流器 |
| `circuit_breaker.rs` | 基于 tokio 的异步状态机 |
| `envelope.rs` | serde_json 序列化 |
| `envelope_builder.rs` | Envelope 构建器 |
| `flatbuffers_serde.rs` | FlatBuffers 可选序列化 |
| `intent_orchestrator.rs` | Intent 编排 |
| `trace_serde.rs` | Trace 序列化 |
| `ttl_cache.rs` | O(1) LRU + 懒过期 |
| `utils/` | LRU + 时钟工具 |

## 目录结构

```
corecore/
├── src/
│   ├── lib.rs                 # PyO3 模块入口
│   ├── rule_engine.rs        # AC 自动机 + LRU
│   ├── handler_matcher.rs    # handler 匹配
│   ├── idempotency.rs        # parking_lot + DashMap
│   ├── rate_limiter.rs       # 滑动窗口
│   ├── token_bucket.rs       # 令牌桶
│   ├── circuit_breaker.rs    # tokio 异步状态机
│   ├── envelope.rs           # serde_json 序列化
│   ├── envelope_builder.rs   # Envelope 构建器
│   ├── flatbuffers_serde.rs  # FlatBuffers（可选）
│   ├── intent_orchestrator.rs # Intent 编排
│   ├── trace_serde.rs        # Trace 序列化
│   ├── ttl_cache.rs          # LRU + TTL
│   └── utils/               # LRU + 时钟
├── tests/
├── benchmarks/
├── Cargo.toml
└── pyproject.toml
```

## 构建

```bash
cd corecore

# 开发构建
maturin develop

# 发布构建
maturin develop --release

# 构建 wheel
maturin build --release

# Rust 测试
cargo test --release

# 启用 FlatBuffers
cargo build --features flatbuffers
maturin develop --features flatbuffers
```

## 使用

```python
# 从 corepkg 入口调用（推荐）
from corepkg.runtime.idempotency import create_idempotency_store
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter

# 幂等存储
store = create_idempotency_store(max_size=10000, ttl_seconds=3600)
claimed = store.claim("unique-key")

# 限流
limiter = SlidingWindowRateLimiter(max_per_minute=30)
if limiter.allow("peer:default"):
    ...

# 直接使用 Rust API
from corecore import RuleEngine, HandlerMatcher

engine = RuleEngine(cache_capacity=10000)
engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
results = engine.match_batch(["我要取消订单"], ["type1"])
```

## RuleEngine

| 规则类型 | 说明 |
| --- | --- |
| Keyword | 关键词匹配（AC 自动机） |
| Regex | 正则表达式匹配 |
| Type | 消息类型匹配 |
| Source | 来源匹配 |
| MsgKind | 消息种类匹配 |

## 性能数据

| 测试项 | 吞吐量 |
| --- | --- |
| RuleEngine 单次匹配 | ~250,000 ops/s |
| RuleEngine 批量匹配 | ~2,600 ops/s |
| IdempotencyStore 批量 | ~3,000 ops/s |
| RateLimiter 批量检查 | ~3,300 ops/s |
