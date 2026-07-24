# Corecore - 为 Corepkg 提供的高性能 Rust 扩展

> **警告**：本模块属于实验性质。请勿直接修改 `corepkg/`；任何改动都必须经过架构委员会评审。

## 概述

Corecore 以 Rust 实现了 corepkg 中若干性能关键模块：

- **RuleEngine**：基于 LRU 缓存、Aho-Corasick 自动机和批量处理的高性能规则匹配器
- **IdempotencyStore**：基于 parking_lot + DashMap 的线程安全幂等缓存
- **RateLimiter**：查找复杂度 O(1) 的滑动窗口限流器
- **CircuitBreaker**：基于 tokio 的异步熔断器
- **Envelope**：零拷贝的信封序列化（serde_json）

## 架构

```
┌─────────────────────────────────────────────────────────────┐
│                        Python 代码                          │
│   corepkg/                    features/        app/         │
└─────────────────────────────┬───────────────────────────────┘
                              │ imports
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                   Python 适配层                       │
│   corepkg/*_corecore.py    (按需延迟导入 + 回退)        │
└─────────────────────────────┬───────────────────────────────┘
                              │ FFI (PyO3)
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    Rust 核心库                         │
│   corecore/src/                                            │
│   ├── rule_engine.rs      # 预编译正则 + AC 自动机       │
│   ├── idempotency.rs     # parking_lot + DashMap          │
│   ├── rate_limiter.rs    # 滑动窗口，O(1) 查找           │
│   ├── circuit_breaker.rs  # 基于 tokio 的异步状态机        │
│   └── envelope.rs         # serde_json 序列化              │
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
├── python/                 # Python 包（用于回退）
│   └── __init__.py        # 延迟导入 + 回退逻辑
├── benchmarks/
│   ├── benchmark.py        # 性能基准测试
│   ├── profiler.py         # 带内存分析的基准测试
│   ├── optimization_loop.py # 自动化优化迭代器
│   └── auto_optimizer.py    # 优化策略框架
├── src/
│   ├── lib.rs              # PyO3 模块入口
│   ├── rule_engine.rs      # 规则匹配引擎（LRU + AC 自动机）
│   ├── idempotency.rs      # 幂等存储
│   ├── rate_limiter.rs     # 滑动窗口限流器
│   ├── circuit_breaker.rs   # 异步熔断器
│   ├── envelope.rs          # 信封序列化
│   └── utils/
│       ├── mod.rs
│       ├── lru.rs
│       └── time.rs
└── tests/
    ├── README.md
    └── test_core.py         # Python 测试
```

## 构建

```bash
# 开发构建（快速）
maturin develop

# 发布构建（启用全部优化）
maturin develop --release

# 构建可分发的 wheel 包
maturin build --release

# 运行 Rust 单元测试
cargo test --release

# 运行全部测试
maturin develop --release && pytest
```

## 跨平台分发

Rust 编译的 Python 扩展（`.pyd`/`.so`）与平台和 Python 版本强绑定，需要在目标机器上本地编译。

### 安装 Rust 和 maturin

```bash
# 安装 Rust（Linux/macOS）
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh

# 安装 maturin
pip install maturin
```

### 编译

```bash
cd corecore

# 开发构建
maturin develop

# 或发布构建
maturin develop --release
```

### Fallback 保护机制

即使没有 Rust 扩展，应用仍能正常运行（降级到纯 Python 实现）：

```python
from corecore import get_backend_info

info = get_backend_info()
print(f"后端: {info['backend']}")  # "rust" 或 "python"
```

### 兼容性要求

| 项目 | 要求 |
|------|------|
| Python 版本 | 3.12（必须精确匹配） |
| 架构 | x86_64 → x86_64 |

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

## 技术决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 构建工具 | maturin | PyO3 官方构建工具，支持 `pip install -e .` |
| 异步模型 | tokio async | 原生 async，无需 GIL 即可运行 |
| 并发原语 | parking_lot + DashMap | 读路径无锁，锁竞争极小 |
| 缓存 | 带 ahash 的 LRU | O(1) 查找，hash 不易冲突 |
| 序列化 | serde_json | 经过广泛测试，高性能 |
| 多模式匹配 | Aho-Corasick | O(N) 复杂度，比逐个 contains 快 |

## 基准测试

运行基准测试以验证性能：

```bash
# 使用 release 配置构建
maturin develop --release

# 运行基准测试
python benchmarks/benchmark.py
```

## 贡献指南

1. 所有针对 `corecore/` 的 PR 都必须经过架构委员会评审
2. 合入前必须提供基准测试中可见的性能提升
3. 保持与 Python 回退实现的兼容性
4. 明确标注 FFI 边界
5. 运行 `cargo test --release` 确保所有单元测试通过
