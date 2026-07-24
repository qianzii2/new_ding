# Corecore Python 适配层

本目录存放 `corecore` 的 Python 包。

## 用途

`corecore` 是一个高性能的 Rust 扩展库，为 `corepkg` 中若干性能关键模块提供优化实现。Python 适配层在 Rust 扩展不可用时能够透明地回退到纯 Python 实现，从而保持上层调用一致。

## 架构

```
┌─────────────────────────────────────────────┐
│              应用层代码                      │
│    from corepkg.runtime.idempotency_corecore │
└─────────────────────┬───────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────┐
│         corepkg/*_corecore.py               │
│  （延迟导入 + 回退逻辑）                    │
└─────────────────────┬───────────────────────┘
                      │
         ┌────────────┴────────────┐
         │                         │
         ▼                         ▼
┌─────────────────┐     ┌─────────────────────┐
│  Rust 后端      │     │  Python 回退        │
│  (corecore.*)   │     │  (corepkg.*)        │
└─────────────────┘     └─────────────────────┘
```

## 模块列表

| 模块 | Rust 后端 | Python 回退 | 说明 |
|------|-----------|-------------|------|
| `RuleEngine` | `corecore.rule_engine` | `corepkg.contracts.rule` | 带预编译正则和 AC 自动机的规则匹配 |
| `IdempotencyStore` | `corecore.idempotency` | `corepkg.runtime.idempotency` | 线程安全幂等缓存，支持 generation fence |
| `RateLimiter` | `corecore.rate_limiter` | `corepkg.crosscutting.pillars.rate_limit` | 滑动窗口限流器 |
| `CircuitBreaker` | `corecore.circuit_breaker` | `corepkg.runtime.resilience` | 异步熔断器 |
| `Envelope` | `corecore.envelope` | `corepkg.contracts.envelope` | 消息信封序列化 |

## 使用方式

### 自动选择后端

```python
from corepkg.runtime.idempotency_corecore import IdempotencyStore, RUST_AVAILABLE

print(f"正在使用 Rust 后端: {RUST_AVAILABLE}")

store = IdempotencyStore(max_size=10_000, ttl_seconds=3600)
result = store.claim("unique-key")
if result.claimed:
    # 处理消息
    store.complete("unique-key", result.generation)
```

### 查看后端信息

```python
from corecore.python import get_backend_info

info = get_backend_info()
print(info)
# {'rust_available': True, 'backend': 'rust', 'version': '0.1.0'}
```

### 批量操作（推荐）

```python
from corecore import RuleEngine

engine = RuleEngine(cache_capacity=10000)
engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
engine.add_regex_rule(r"order-\d{6,}")

# 批量匹配 - 高性能
texts = [f"测试消息{i}" for i in range(1000)]
types = ["dingtalk.message"] * 1000
results = engine.match_batch(texts, types)
```

## 后端检测

适配层会自动选择合适的后端：

1. **Rust 可用**：成功导入 `corecore` → 使用 Rust 实现
2. **Rust 不可用**：导入失败 → 透明回退到 Python 实现

## 构建

```bash
# 开发构建
maturin develop

# 发布构建（启用全部优化）
maturin develop --release

# 构建 wheel 包
maturin build --release
```

## 新增模块流程

如需在 `corecore` 中新增模块：

1. 在 `corecore/src/` 中实现 Rust 模块
2. 在 `corecore/src/lib.rs` 中导出对应的类
3. 在 `corepkg/*_corecore.py` 中创建适配器
4. 在 `corecore/python/__init__.py` 中加入回退逻辑

### 适配器模板

```python
_RUST_AVAILABLE = False
try:
    from corecore import MyNewModule as _RustMyNewModule
    _RUST_AVAILABLE = True
except ImportError:
    pass

if _RUST_AVAILABLE:
    MyNewModule = _RustMyNewModule
else:
    from corepkg.my_module import MyNewModule
```

## 性能提示

- **使用批量 API**：`match_batch()`、`claim_batch()`、`check_batch()` 等批量接口性能远优于循环调用单条操作
- **预热缓存**：RuleEngine 在首次匹配时会构建缓存，建议在生产环境预热
- **保持连接**：CircuitBreaker 的状态存储在内存中，重启后会重置

## 版本历史

| 版本 | 说明 |
|------|------|
| 0.2.0 | 新增 Envelope 适配层，补充完整 API 文档，修复多个历史漏洞（ReDoS 防护、Generation Fence 等） |
| 0.1.0 | 初始版本，支持 RuleEngine、IdempotencyStore、RateLimiter、CircuitBreaker、Envelope |
