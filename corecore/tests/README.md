# Corecore 测试

本目录包含 Corecore 的 Rust 单元测试。基准测试位于 `corecore/benchmarks/`。

## 测试结构

```
tests/
├── README.md
└── test_performance.py   # Python 性能测试
```

## 运行测试

```bash
# 运行全部测试（Rust + Python）
maturin develop --release && pytest

# 仅运行 Rust 单元测试
cargo test --release

# 仅运行 Python 测试
pytest tests/ -v

# 运行性能测试
pytest tests/test_performance.py -v
```

## 测试类型

### Rust 单元测试

位于 `corecore/src/*.rs` 中的 `#[cfg(test)]` 模块：
- `rule_engine::tests` - 规则引擎测试（包含 ReDoS 防护测试）
- `idempotency::tests` - 幂等存储测试
- `rate_limiter::tests` - 限流器测试
- `circuit_breaker::tests` - 熔断器测试
- `envelope::tests` - 信封序列化测试
- `utils::tests` - 工具函数测试

### Python 性能测试

位于 `tests/test_performance.py`：
- RuleEngine 性能验证
- IdempotencyStore 性能验证
- 批量操作性能测试

## 基准测试

位于 `corecore/benchmarks/` 目录：

| 文件 | 说明 |
| --- | --- |
| `benchmark.py` | 主要性能基准测试 |
| `profiler.py` | 带内存分析的基准测试框架 |
| `auto_optimize.py` | 自动化优化迭代器 |

运行基准测试：
```bash
python benchmarks/benchmark.py
```

## 基准测试结果解读

### 关键指标

- **Mean**: 平均执行时间（越低越好）
- **Median**: 中位数执行时间（抗噪声）
- **StdDev**: 标准差（稳定性指标）
- **Ops/sec**: 每秒操作数（越高越好）

### 当前性能目标

| 测试项 | 目标 | 当前 |
| --- | --- | --- |
| RuleEngine 批量 (1000条) | < 0.5 ms | ~0.38 ms |
| IdempotencyStore 批量 (1000条) | < 0.5 ms | ~0.33 ms |
| RateLimiter 批量检查 (1000条) | < 0.5 ms | ~0.30 ms |

## 添加新测试

### 添加 Rust 测试

```rust
#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn my_new_test() {
        // 测试代码
    }
}
```

### 添加 Python 测试

```python
def test_my_new_feature():
    from corecore import MyClass
    # 测试代码
```

## CI/CD

所有 PR 必须通过以下检查：

1. `cargo test --release` - Rust 单元测试
2. `pytest tests/` - Python 测试
3. `python benchmarks/benchmark.py` - 性能基准（可选，性能下降时必须）
