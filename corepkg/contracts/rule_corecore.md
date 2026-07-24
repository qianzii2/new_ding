# Rule Engine Adapter

> **模块**: `corepkg.contracts.rule_corecore`

本模块提供 Rust 加速版的规则引擎，同时保持与原始 `corepkg.contracts.rule` 的 API 兼容。

## 设计目标

1. **零侵入**: 业务代码无需修改，直接导入本模块即可获得 Rust 加速
2. **自动回退**: Rust 扩展不可用时自动回退到纯 Python 实现
3. **API 兼容**: RuleEngine 使用 Rust，规则类保持 Python 实现

## 架构

```
corepkg.contracts.rule_corecore
           │
           ├── [Rust 可用] ──► corecore.rule_engine (PyRuleEngine)
           │                   Rule 类 ──► Python 实现
           │
           └── [Rust 不可用] ──► corepkg.contracts.rule (Rule 基类实现)
```

## 使用方法

### 基础用法

```python
from corepkg.contracts.rule_corecore import (
    RUST_AVAILABLE,
    Rule,
    TypeRule,
    KeywordRule,
    RegexRule,
)

print(f"Rust 加速: {RUST_AVAILABLE}")

# TypeRule 示例
rule = TypeRule("dingtalk.*")
matches = rule.matches(envelope)

# KeywordRule 示例
rule = KeywordRule("订单", "取消", case_sensitive=False)

# RegexRule 示例
rule = RegexRule(r"order-\d{6,}")
```

### 直接使用 Rust API

当 Rust 可用时，可以直接使用高性能的批量 API：

```python
from corecore import RuleEngine

engine = RuleEngine(cache_capacity=10000)
engine.add_keyword_rule(["订单", "取消"], case_sensitive=False)
engine.add_regex_rule(r"order-\d{6,}")
engine.add_type_rule("dingtalk.*")
engine.add_source_rule(kind="dingtalk", names=["bot1"])
engine.add_msg_kind_rule(["text", "image"])

# 批量匹配（高性能）
texts = ["我要取消订单", "hello", "order-123456"]
types = ["type1", "type2", "type3"]
msg_kinds = [["text"], None, ["text"]]       # 每条可指定 msg_kind 或 None
sources = [{"kind": "dingtalk", "name": "bot1"}, None, None]
results = engine.match_batch(texts, types, msg_kinds=msg_kinds, sources=sources)
# results: list[list[bool]] — 外层 len=消息数，内层 len=规则数
```

## API 差异

### Python 回退 (corepkg.contracts.rule)

| 类 | 说明 |
|---|---|
| `Rule` | 抽象基类 |
| `TypeRule` | 类型模式匹配 (`*`, `.*`, `.**`) |
| `KeywordRule` | 关键词匹配 |
| `RegexRule` | 正则表达式匹配 |
| `AllRule` | 全匹配（兜底） |
| `AnyRule` | 任意匹配 |
| `NotRule` | 取反 |

### Rust 加速 (corecore.rule_engine)

| 方法 | 说明 |
|-----|---|
| `add_keyword_rule()` | 添加关键词规则（多模式，Aho-Corasick） |
| `add_regex_rule()` | 添加正则规则（带 ReDoS 防护） |
| `add_type_rule()` | 添加类型规则（支持 `*` / `.*` / `.**`） |
| `add_source_rule()` | 按来源过滤（kind / names） |
| `add_msg_kind_rule()` | 按消息类型过滤 |
| `match_batch()` | 批量匹配（支持 msg_kinds / sources 过滤） |
| `match_text()` / `match_type()` 等 | 单字段匹配 |
| `clear_cache()` / `cache_stats()` | 缓存管理 |

### 重要说明

> **注意**: `TypeRule`、`KeywordRule`、`RegexRule` 类无论 Rust 是否可用都使用 Python 实现，因为它们是独立规则对象（用于 `@handler` 装饰器的规则组合），而非 RuleEngine 的内部方法。只有 `RuleEngine` 类使用 Rust 加速。

## 性能对比

| 操作 | Python | Rust | 提升 |
|------|--------|------|------|
| 单次正则匹配 | ~5μs | ~0.5μs | 10x |
| 批量 1000 条 | ~50ms | ~5ms | 10x |
| LRU 缓存命中 | N/A | O(1) | - |

## 注意事项

1. Rust 版本的 `RuleEngine` 是状态机，添加规则后不要频繁重建
2. 批量 API `match_batch()` 减少了 FFI 调用开销，高频场景优先使用
3. 缓存容量默认为 10000，可根据实际规则数量调整
