# Resilience Adapter

> **模块**: `corepkg.runtime.resilience_corecore`

本模块提供 Rust 加速版的熔断器 (Circuit Breaker) 和重试 (Retry) 机制。

## 设计目标

1. **异步优先**: 使用 tokio 原生异步支持
2. **高并发**: 支持 50+ peer 的高并发熔断管理
3. **自动回退**: Rust 扩展不可用时自动回退到纯 Python 实现

## 架构

```
corepkg.runtime.resilience_corecore
                    │
                    ├── [Rust 可用] ──► corecore.circuit_breaker (PyCircuitBreaker)
                    │
                    └── [Rust 不可用] ──► corepkg.runtime.resilience (CircuitBreaker)
```

## 使用方法

### 基础用法

```python
from corepkg.runtime.resilience_corecore import (
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    CircuitBreakerConfig,
    RetryConfig,
    with_retry,
    create_breaker,
    create_registry,
    RUST_AVAILABLE,
)

print(f"Rust 加速: {RUST_AVAILABLE}")

# 方式一：直接创建
breaker = CircuitBreaker(
    name="dingtalk",
    failure_threshold=5,
    success_threshold=2,
    recovery_timeout_secs=30.0,
)

# 方式二：使用工厂函数
breaker = create_breaker(
    name="dingtalk",
    failure_threshold=5,
    success_threshold=2,
    recovery_timeout_secs=30.0,
)
```

### 熔断器操作

```python
import asyncio


async def make_request():
    # 检查是否可以继续（返回 (bool, str) 元组）
    can_proceed, state = await breaker.can_proceed()

    if not can_proceed:
        raise CircuitOpenError(f"Circuit '{breaker.name}' is OPEN")

    try:
        result = await peer.send_text("hello")
        await breaker.record_success()
        return result
    except Exception as e:
        await breaker.record_failure()
        raise


# 获取状态（返回 PyCircuitState 对象，包含 state/failure_count/success_count/last_failure_elapsed）
state = await breaker.get_state()
print(f"State: {state.state}")
print(f"Failures: {state.failure_count}")
print(f"Successes: {state.success_count}")
print(f"Last failure elapsed: {state.last_failure_elapsed}")

# 重置熔断器
await breaker.reset()
```

### 熔断器注册表

```python
# 创建注册表管理多个熔断器
registry = create_registry(
    failure_threshold=5,
    success_threshold=2,
    recovery_timeout_secs=30.0,
)

# 获取或创建熔断器（同步）
breaker1 = registry.get_or_create("dingtalk")
breaker2 = registry.get_or_create("feishu")

# 查看所有熔断器
names = registry.names()
print(f"Registered breakers: {names}")

# 清空所有
registry.clear()
```

### 带重试的请求

```python
async def robust_request():
    return await with_retry(
        lambda: peer.send_text("hello"),
        config=RetryConfig(max_attempts=3, base_delay=1.0),
        circuit_breaker=breaker,
    )
```

## 状态机

```
                    ┌───────────────┐
                    │    CLOSED     │  (正常，请求通过)
                    └───────┬───────┘
                            │
            连续失败 >= threshold
                            │
                            ▼
                    ┌───────────────┐
                    │     OPEN      │  (熔断，快速失败)
                    └───────┬───────┘
                            │
            recovery_timeout 到达
                            │
                            ▼
                    ┌───────────────┐
                    │   HALF_OPEN   │  (半开，允许探测)
                    └───────┬───────┘
                            │
            连续成功 >= threshold   探测失败
                            │              │
                            ▼              ▼
                    ┌───────────────┐  ┌───────────────┐
                    │    CLOSED     │  │     OPEN      │
                    └───────────────┘  └───────────────┘
```

## API 对比

### 参数差异

| 参数 | Rust (corecore) | Python (corepkg) | 说明 |
|------|------------------|------------------|------|
| `recovery_timeout` | `recovery_timeout_secs` | `recovery_timeout` | 时间单位不同 |

### 功能对比

| 功能 | Rust | Python | 说明 |
|------|------|--------|------|
| `can_proceed` | ✅ | ✅ | 检查是否可执行 |
| `record_success` | ✅ | ✅ | 记录成功 |
| `record_failure` | ✅ | ✅ | 记录失败 |
| `get_state` | ✅ | ✅ | 获取状态 |
| `reset` | ✅ | ✅ | 重置 |
| `Registry` | ✅ | ❌ | 多熔断器管理 |
| `with_retry` | ❌ | ✅ | 重试包装器 |

## 性能对比

| 操作 | Python | Rust | 提升 |
|------|--------|------|------|
| 状态检查 | ~50μs | ~5μs | 10x |
| 50 并发 breakers | ~500ms | ~50ms | 10x |

## 注意事项

1. **异步 API**: Rust 版本使用 async/await，必须在异步上下文中使用
2. **Registry**: Python 版本没有 Registry，需要时可使用 dict 管理
3. **with_retry**: Rust 版本不直接提供，需要在 Python 侧封装
