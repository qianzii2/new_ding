# Envelope Adapter

> **模块**: `corepkg.contracts.envelope_corecore`

本模块提供 Rust 加速版的消息信封（Envelope）处理，同时保持与原始 `corepkg.contracts.envelope` 的 API 兼容。

## 设计目标

1. **高性能序列化**: 使用 serde_json 实现快速的 JSON 序列化/反序列化
2. **真正的 UUID**: 使用真正的 UUID v4 生成信封 ID，而非时间戳拼接
3. **自动回退**: Rust 扩展不可用时自动回退到纯 Python 实现

## 架构

```
corepkg.contracts.envelope_corecore
                      │
                      ├── [Rust 可用] ──► corecore.envelope (PyEnvelope)
                      │
                      └── [Rust 不可用] ──► corepkg.contracts.envelope (msgspec.Struct)
```

## 使用方法

### 基础用法

```python
from corepkg.contracts.envelope_corecore import (
    Envelope,
    from_dict,
    RUST_AVAILABLE,
)

print(f"Rust 加速: {RUST_AVAILABLE}")

# 创建信封
env = Envelope(
    type="dingtalk.message",
    msg_kind="text",
    text="Hello, World!",
)
print(f"Envelope ID: {env.id}")

# 从字典创建
data = {
    "id": "abc123",
    "type": "dingtalk.message",
    "text": "Test message",
}
env = from_dict(data)
```

### JSON 序列化

```python
# 序列化到 JSON
json_str = env.to_json()
print(json_str)

# 从 JSON 反序列化
env2 = Envelope.from_json(json_str)
```

### 获取信封属性

```python
# 获取来源键
source_key = env.source_key()  # 如 "dingtalk:bot"

# 获取匹配键
match_key = env.match_key()  # 用于规则匹配
```

## API 对比

### 参数差异

| 参数 | Rust (corecore) | Python (corepkg) | 说明 |
|------|-----------------|------------------|------|
| ID 生成 | UUID v4 | UUID 前 12 位 hex | Rust 使用完整 UUID |

### 功能对比

| 功能 | Rust | Python | 说明 |
|------|------|--------|------|
| `to_json()` | ✅ | ✅ | 序列化为 JSON 字符串 |
| `from_json()` | ✅ | ❌ | 从 JSON 反序列化 |
| `to_dict()` | ✅ | ✅ (原生) | 转换为 Python dict |
| `from_dict()` | ✅ | ✅ | 从 dict 创建 |
| `source_key()` | ✅ | ❌ | 获取来源键 |
| `match_key()` | ✅ | ❌ | 获取匹配键 |

## 性能对比

| 操作 | Python | Rust | 提升 |
|------|--------|------|------|
| JSON 序列化 | ~50μs | ~5μs | 10x |
| JSON 反序列化 | ~60μs | ~8μs | 7.5x |
| 字典转换 | ~20μs | ~3μs | 6.7x |

## 注意事项

1. **ID 格式差异**: Rust 版本使用完整的 32 字符 UUID，Python 版本使用 12 位 hex
2. **类型兼容性**: Rust Envelope 的 content/raw 字段使用 `HashMap<String, String>`，转换为 Python 时可能丢失嵌套结构
3. **Frozen**: Python 版本使用 `msgspec.Struct(frozen=True)`，Rust 版本不强制不可变
