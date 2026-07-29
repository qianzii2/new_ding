# Corecore - 为 corepkg 提供的高性能 Rust 扩展

## 概述

Corecore 以 Rust 实现了 corepkg 中若干性能关键模块，提供 Python 回退保证：

| 模块 | 说明 | 性能指标 |
| --- | --- | --- |
| **RuleEngine** | LRU 缓存 + Aho-Corasick 自动机 + 批量处理 | ~250,000 ops/s |
| **IdempotencyStore** | parking_lot + DashMap 线程安全 | ~3,000 ops/s |
| **SlidingWindowRateLimiter** | 滑动窗口限流器 | ~3,300 ops/s |
| **TokenBucketRateLimiter** | 令牌桶限流器 | O(1) check |
| **CircuitBreaker** | 基于 tokio 的异步状态机 | - |
| **Envelope 序列化** | serde_json + 可选 FlatBuffers | ~300,000 ops/s |

## 架构

```
┌─────────────────────────────────────────────────────────────┐
│                        Python 代码                          │
│   corepkg/                    features/        app/         │
└─────────────────────────────┬───────────────────────────────┘
                              │ imports
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                   Python 适配层                             │
│   corepkg/runtime/idempotency_corecore.py                  │
│   corepkg/runtime/rate_limiter_corecore.py                 │
│   corepkg/contracts/envelope_corecore.py                   │
│   corepkg/crosscutting/pillars/token_bucket_corecore.py    │
│   corepkg/runtime/resilience_corecore.py                   │
└─────────────────────────────┬───────────────────────────────┘
                              │ FFI (PyO3)
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    Rust 核心库                              │
│   corecore/src/                                            │
│   ├── rule_engine.rs      # 预编译正则 + AC 自动机         │
│   ├── idempotency.rs     # parking_lot + DashMap           │
│   ├── rate_limiter.rs    # 滑动窗口限流器                  │
│   ├── token_bucket.rs   # 令牌桶限流器                    │
│   ├── circuit_breaker.rs  # 基于 tokio 的异步状态机         │
│   ├── envelope.rs         # serde_json 序列化              │
│   ├── flatbuffers_serde.rs # FlatBuffers 可选序列化        │
│   └── utils/             # LRU 缓存 + 单调时钟             │
└─────────────────────────────────────────────────────────────┘
```

## 性能原则

1. **优先使用批量 API**：通过批量操作最小化 FFI 调用次数
2. **零拷贝**：在合适场景下使用 buffer protocol
3. **尽量留在 Rust 内**：核心循环不应跨越 Python 边界
4. **释放 GIL**：I/O 与可并行计算场景务必释放 GIL
5. **避免 PyObject 开销**：优先使用原生类型（Vec、&str）而非 PyObject

## 目录结构

```
corecore/
├── Cargo.toml              # Rust 依赖
├── pyproject.toml          # maturin 构建配置
├── build.rs               # FlatBuffers schema 编译（可选）
├── src/
│   ├── lib.rs             # PyO3 模块入口
│   ├── rule_engine.rs      # 规则匹配引擎（LRU + AC 自动机）
│   ├── idempotency.rs      # 幂等存储
│   ├── rate_limiter.rs     # 滑动窗口限流器
│   ├── token_bucket.rs     # 令牌桶限流器
│   ├── circuit_breaker.rs   # 异步熔断器
│   ├── envelope.rs          # 信封序列化
│   ├── flatbuffers_serde.rs # FlatBuffers 可选序列化
│   └── utils/
│       ├── mod.rs
│       ├── lru.rs
│       └── time.rs
└── benchmarks/
    ├── README.md           # 基准测试文档
    ├── benchmark.py         # 性能基准测试
    ├── profiler.py         # 带内存分析的基准测试
    └── auto_optimize.py   # 自动化优化迭代器
```

## 构建

### 前置要求

安装 Rust 和 maturin：

```bash
# 安装 Rust（Linux/macOS）
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

# 安装 maturin
pip install maturin
```

### 构建命令

```bash
# 开发构建（快速，调试模式）
maturin develop

# 发布构建（启用全部优化 + LTO）
maturin develop --release

# 构建可分发的 wheel 包
maturin build --release

# 运行 Rust 单元测试
cargo test --release

# 运行全部测试
maturin develop --release && pytest
```

### FlatBuffers 支持（可选）

```bash
# 安装 flatc 编译器
# macOS
brew install flatbuffers
# Linux
apt install flatbuffers
# Windows
# https://github.com/google/flatbuffers/releases

# 构建时启用 feature
cargo build --features flatbuffers
maturin develop --features flatbuffers
```

## 跨平台分发

Rust 编译的 Python 扩展（`.pyd`/`.so`）与平台和 Python 版本强绑定，需要在目标机器上本地编译。

### 兼容性要求

| 项目 | 要求 |
| --- | --- |
| Python 版本 | 3.12（必须精确匹配） |
| 架构 | x86_64 → x86_64 |

### Fallback 保护机制

即使没有 Rust 扩展，应用仍能正常运行（降级到纯 Python 实现）：

```python
from corepkg.runtime.idempotency_corecore import RUST_AVAILABLE

print(f"正在使用 Rust 后端: {RUST_AVAILABLE}")
```

## 使用方式

### Python API（corepkg/*_corecore.py）

```python
# 当 Rust 不可用时自动回退到 Python 实现
from corepkg.runtime.idempotency_corecore import IdempotencyStore, RUST_AVAILABLE

print(f"正在使用 Rust 后端: {RUST_AVAILABLE}")

store = IdempotencyStore(max_size=10000, ttl_seconds=3600)
claimed = store.claim("unique-key")
if claimed.claimed:
    # 处理消息
    store.complete("unique-key", claimed.generation)
```

### 直接使用 Rust API

```python
from corecore import RuleEngine

engine = RuleEngine(cache_capacity=10000)
engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
engine.add_regex_rule(r"order-\d{6,}")

# 批量匹配（高性能）
texts = ["我要取消订单", "hello", "order-123456"]
types = ["type1", "type2", "type3"]
results = engine.match_batch(texts, types)
```

## RuleEngine 详细说明

RuleEngine 实现了高性能规则匹配，支持多种规则类型：

### 规则类型

| 类型 | 说明 | 示例 |
| --- | --- | --- |
| Keyword | 关键词匹配（使用 AC 自动机） | `["订单", "取消"]` |
| Regex | 正则表达式匹配 | `r"order-\d{6,}"` |
| Type | 消息类型匹配 | `"dingtalk.*"`, `"erp.**"` |
| Source | 来源匹配 | `kind="dingtalk"`, `names=["ops_bot"]` |
| MsgKind | 消息种类匹配 | `["text", "image"]` |

### 缓存机制

- **LRU 缓存**：默认容量 10,000 条
- **版本号**：规则变化时自动递增，避免旧缓存命中错误结果
- **缓存键**：包含 text、type、msg_kind、source、version

### ReDoS 防护

RuleEngine 内置正则表达式安全检查：

- 拒绝超过 500 字符的正则
- 拒绝超过 50 层嵌套的正则
- 拒绝嵌套量词如 `(a+)+`, `(a*)*`

## 基准测试

运行基准测试以验证性能：

```bash
# 使用 release 配置构建
maturin develop --release

# 运行基准测试
cd benchmarks
python benchmark.py
```

**预期性能数据**：

| 测试项 | 性能 | 吞吐量 |
| --- | --- | --- |
| RuleEngine 单次匹配 | ~0.004 ms | ~250,000 ops/s |
| RuleEngine 批量匹配 (1000条) | ~0.38 ms | ~2,600 ops/s |
| IdempotencyStore 批量 (1000条) | ~0.33 ms | ~3,000 ops/s |
| RateLimiter 批量检查 (1000条) | ~0.30 ms | ~3,300 ops/s |
| Envelope 序列化 | ~0.003 ms | ~300,000 ops/s |

## 技术决策

| 决策 | 选择 | 理由 |
| --- | --- | --- |
| 构建工具 | maturin | PyO3 官方构建工具，支持 `pip install -e .` |
| 异步模型 | tokio async | 原生 async，无需 GIL 即可运行 |
| 并发原语 | parking_lot + DashMap | 读路径无锁，锁竞争极小 |
| 缓存 | 带 ahash 的 LRU | O(1) 查找，hash 不易冲突 |
| 序列化 | serde_json / FlatBuffers | 经过广泛测试，高性能 |
| 多模式匹配 | Aho-Corasick | O(N) 复杂度，比逐个 contains 快 |

## 贡献指南

1. 所有针对 `corecore/` 的 PR 都必须经过架构委员会评审
2. 合入前必须提供基准测试中可见的性能提升
3. 保持与 Python 回退实现的兼容性
4. 明确标注 FFI 边界
5. 运行 `cargo test --release` 确保所有单元测试通过
