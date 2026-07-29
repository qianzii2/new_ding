# Corecore 基准测试

本目录包含 Corecore 的性能基准测试和优化工具。

## 文件列表

| 文件 | 说明 |
|------|------|
| `benchmark.py` | 主要性能基准测试脚本 |
| `profiler.py` | 带内存分析的基准测试框架 |
| `auto_optimizer.py` | 优化策略框架 |
| `optimization_loop.py` | 自动化优化迭代器 |

## 快速开始

```bash
# 运行基准测试
cd corecore
maturin develop --release
python benchmarks/benchmark.py
```

## benchmark.py

主要基准测试脚本，测量各个模块的性能。

```bash
python benchmarks/benchmark.py
```

**输出示例：**
```
============================================================
Corecore 性能基准测试
============================================================

[1/7] RuleEngine 单次匹配...
  Mean:          0.0039 ms
  Ops/sec:       256,568

[2/7] RuleEngine 批量匹配 (1000条)...
  Mean:          0.3805 ms
  Ops/sec:       2,628

...
```

## profiler.py

带内存分析的基准测试框架，提供更详细的性能数据。

```python
from benchmarks.profiler import ProfilerBenchmark, print_benchmark_result

def bench_func():
    # 待测试代码
    pass

bench = ProfilerBenchmark(
    name="My Benchmark",
    func=bench_func,
    iterations=1000,
    warmup=100,
    profile_memory=True,
)
result = bench.run()
print_benchmark_result(result)
```

**功能：**
- 精确的时间测量（Mean、Median、Min、Max、P95、P99）
- 内存分析（Peak、Allocated）
- 基准结果对比

## optimization_loop.py

自动化性能优化迭代器，按照指定策略尝试优化。

```python
from benchmarks.optimization_loop import run_all_optimizations

results = run_all_optimizations()
```

**特点：**
- 多次运行取最佳值
- 自动检测性能变化
- 循环运行直到达到稳定状态

## auto_optimizer.py

优化策略框架，支持自定义优化策略。

```python
from benchmarks.auto_optimizer import AutoOptimizer

optimizer = AutoOptimizer(
    name="My Module",
    baseline_func=baseline,
    iterations=100,
    min_improvement_pct=1.0,
    max_no_improve=3,
)
```

## 当前性能数据

| 测试项 | 性能 | 吞吐量 |
|--------|------|--------|
| RuleEngine 单次匹配 | ~0.004 ms | ~250,000 ops/s |
| RuleEngine 批量匹配 (1000条) | ~0.38 ms | ~2,600 ops/s |
| IdempotencyStore 批量 (1000条) | ~0.33 ms | ~3,000 ops/s |
| RateLimiter 批量检查 (1000条) | ~0.30 ms | ~3,300 ops/s |
| Envelope 序列化 | ~0.003 ms | ~300,000 ops/s |

## 优化原则

1. **量化优先**：任何优化必须有基准测试数据支撑
2. **逐步迭代**：每次只做一处改动，便于定位问题
3. **关注热路径**：优先优化频繁调用的代码
4. **避免过度优化**：可读性和可维护性同样重要

## 添加新基准测试

在 `benchmark.py` 中添加新的测试：

```python
def benchmark_my_module():
    """MyModule 基准测试"""
    from corecore import MyModule

    module = MyModule()

    def run():
        module.process(data)

    return run

# 在 run_all_benchmarks() 中添加
print("\n[8/8] MyModule 操作...")
results["my_module"] = print_benchmark_result(
    benchmark("MyModule 操作", benchmark_my_module())
)
```
