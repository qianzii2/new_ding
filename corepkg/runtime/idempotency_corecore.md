# Idempotency Store Adapter

> **模块**: `corepkg.runtime.idempotency_corecore`（已合并入 `corepkg.runtime.idempotency`）

> 本文档为旧路径适配层说明。当前实现已经把 Rust 集成直接放进 `corepkg/runtime/idempotency.py`，**没有 Python 回退**。推荐直接使用 `corepkg.runtime.idempotency`：

```python
from corepkg.runtime.idempotency import (
    IdempotencyStore,
    create_idempotency_store,
)
```

原 `corepkg.runtime.idempotency_corecore` 模块路径已不再导出。

## 设计目标

1. **原子操作**: claim/complete/release 原子执行，无竞态条件
2. **必选 Rust 后端**: corecore 未编译时 `create_idempotency_store` 会抛 `RuntimeError`
3. **零改动**: 业务代码无需修改，直接使用 `corepkg.runtime.idempotency` 即可

## 架构

```
corepkg.runtime.idempotency
                    │
                    └──► corecore.idempotency (PyIdempotencyStore)
                          └──► 失败时 RuntimeError（无 Python 回退）
```

## 使用方法

### 基础用法

```python
from corepkg.runtime.idempotency import (
    IdempotencyStore,
    create_idempotency_store,
)

# 方式一：直接创建
store = IdempotencyStore(max_size=10_000, ttl_seconds=3600)

# 方式二：使用工厂函数
store = create_idempotency_store(max_size=10_000, ttl_seconds=3600)
```

### 幂等操作

```python
# 1. Claim - 尝试声明幂等键
result = store.claim("unique-message-id")
if result.claimed:
    # 首次处理，可以执行业务逻辑
    try:
        await process_message()
        # complete/release 需要传入 claim 时返回的 generation 作为 fence
        store.complete("unique-message-id", result.generation)
    except Exception:
        store.release("unique-message-id", result.generation)
        raise
else:
    # 已处理过，跳过或返回缓存结果
    print(f"消息已处理: was_completed={result.was_completed}")

# 2. 检查是否已处理
if store.is_seen("unique-message-id"):
    print("消息已存在")

# 3. 批量操作
keys = ["id1", "id2", "id3"]
results = store.claim_batch(keys)  # [(key, claimed: bool, generation: int), ...]
for key, claimed, gen in results:
    if claimed:
        store.complete(key, gen)
```

### 查看状态

```python
# 获取统计信息
stats = store.stats()
print(stats)
# {'total': 100, 'processing': 5, 'completed': 90, 'expired': 5, 'max_size': 10000}

# 查看当前大小
print(f"当前条目数: {len(store)}")
```

## API 对比

### 参数差异

| 参数 | Rust (corecore) | Python (corepkg) | 说明 |
|------|------------------|------------------|------|
| `ttl_seconds` | `ttl_seconds` | `ttl_s` | TTL 参数名不同 |

### 功能对比

| 功能 | Rust | Python | 说明 |
|------|------|--------|------|
| `claim` | ✅ | ✅ | 原子声明，返回 `ClaimResult` 含 `generation` |
| `complete` | ✅ | ✅ | 需传入 `generation`（fence token） |
| `release` | ✅ | ✅ | 需传入 `generation`（fence token） |
| `is_seen` | ✅ | ✅ | 检查存在 |
| `is_completed` | ✅ | ✅ | 检查完成 |
| `is_processing` | ✅ | ❌ | 检查是否处理中 |
| `claim_batch` | ✅ | ❌ | 批量声明，返回 `list[(key, claimed, generation)]` |
| `complete_batch` | ✅ | ❌ | 批量完成 |
| `release_batch` | ✅ | ❌ | 批量释放 |
| `is_seen_batch` | ✅ | ❌ | 批量检查 |
| `stats` | ✅ | ✅ | 统计信息（含 processing/completed/expired 区分） |
| `force_cleanup` | ✅ | ❌ | 强制清理 |

## 性能对比

| 操作 | Python | Rust | 提升 |
|------|--------|------|------|
| 单次 claim | ~30μs | ~3μs | 10x |
| 批量 1000 条 | ~300ms | ~30ms | 10x |
| 并发 100 | ~500ms | ~50ms | 10x |

## 注意事项

1. **TTL 清理**: Rust 版本在后台自动清理过期条目
2. **内存管理**: 达到 max_size 时会 LRU 淘汰旧条目
3. **批量操作**: 高频场景优先使用批量 API 减少 FFI 开销
4. **必选依赖**: corecore 未编译时 `create_idempotency_store` 会抛 `RuntimeError`，无 Python 回退
