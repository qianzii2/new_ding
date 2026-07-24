# Rate Limiter Adapter

> **模块**: `corepkg.crosscutting.pillars.rate_limit_corecore`

本模块提供 Rust 加速版的滑动窗口限流器，同时保持与原始 `corepkg.crosscutting.pillars.rate_limit` 的 API 兼容。

## 设计目标

1. **O(1) 查找**: 使用 DashMap 实现常量时间复杂度的限流检查
2. **滑动窗口**: 精确的滑动窗口算法，不是简单的计数器
3. **自动回退**: Rust 扩展不可用时自动回退到纯 Python 实现

## 架构

```
corepkg.crosscutting.pillars.rate_limit_corecore
                                    │
                                    ├── [Rust 可用] ──► corecore.rate_limiter (PySlidingWindowRateLimiter)
                                    │
                                    └── [Rust 不可用] ──► corepkg.crosscutting.pillars.rate_limit
```

## 使用方法

### 基础用法

```python
from corepkg.crosscutting.pillars.rate_limit_corecore import (
    SlidingWindowRateLimiter,
    create_limiter,
    RUST_AVAILABLE,
)

print(f"Rust 加速: {RUST_AVAILABLE}")

# 方式一：直接创建（接受 Envelope）
limiter = SlidingWindowRateLimiter(max_per_minute=30, window_seconds=60.0)

# 方式二：使用工厂函数
limiter = create_limiter(max_per_minute=30, window_seconds=60.0)
```

### 直接使用 Rust API（接受 kind, name）

```python
# 通过 corecore.python 适配层
from corecore import RateLimiter

impl = RateLimiter(max_per_window=30, window_seconds=60.0)

requests = [
    ("dingtalk", "user1"),
    ("dingtalk", "user2"),
    ("dingtalk", "user1"),  # user1 的第二次请求
]
results = impl.check_batch(requests)

for (kind, name), result in zip(requests, results):
    print(f"{kind}/{name}: allowed={result.allowed}, remaining={result.remaining}")
```

## API 对比

### 参数差异

| 参数 | Rust (corecore) | Python (corepkg) | 说明 |
|------|------------------|------------------|------|
| 构造函数 | `max_per_window, window_seconds` | `max_per_minute` | 参数名不同 |

### 功能对比

| 功能 | Rust | Python | 说明 |
|------|------|--------|------|
| `check` | ✅ | ✅ | 检查限流 |
| `check_batch` | ✅ | ❌ | 批量检查 |
| `get_usage` | ✅ | ❌ | 获取使用量 |
| `reset` | ✅ | ❌ | 重置单个来源 |
| `reset_all` | ✅ | ❌ | 重置所有来源 |
| `stats` | ✅ | ❌ | 统计信息 |
| `remove_source` | ✅ | ❌ | 移除来源 |
| `source_count` | ✅ | ❌ | 来源计数 |

## 算法说明

### 滑动窗口

Rust 版本使用真正的滑动窗口算法：

```
时间线: |----60秒窗口----|
        [req1][req2][req3]        <- 当前窗口内的请求

新请求到达时：
1. 移除窗口外（>60秒）的旧请求
2. 检查窗口内请求数是否达到限制
3. 如果未达到，加入新请求时间戳
4. 返回允许/拒绝
```

### Python 回退

Python 版本使用简化的 deque 实现：

```python
bucket = deque(maxlen=max+5)  # 保留一些余量
while now - bucket[0] > window:
    bucket.popleft()
if len(bucket) >= max:
    return False, "rate_limit"
bucket.append(now)
```

## 性能对比

| 操作 | Python | Rust | 提升 |
|------|--------|------|------|
| 单次 check | ~20μs | ~2μs | 10x |
| 批量 1000 条 | ~200ms | ~20ms | 10x |
| 100 并发来源 | ~100ms | ~10ms | 10x |

## 注意事项

1. **滑动窗口**: Rust 版本使用精确的滑动窗口，不是固定窗口
2. **来源隔离**: 每个 (kind, name) 组合独立计数
3. **内存管理**: 不活跃的来源会自动清理
