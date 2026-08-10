# corecore benchmarks

## 快速开始

```bash
cd corecore
maturin develop --release
python benchmarks/benchmark.py
```

## 基准测试

### benchmark.py

```bash
python benchmarks/benchmark.py
```

输出示例：
```
RuleEngine 单次匹配... Mean: 0.0039 ms, Ops/sec: 256,568
RuleEngine 批量匹配 (1000条)... Mean: 0.3805 ms, Ops/sec: 2,628
```

### profiler.py

带内存分析的基准测试：

```python
from benchmarks.profiler import ProfilerBenchmark

bench = ProfilerBenchmark(name="My Benchmark", func=my_func, iterations=1000, profile_memory=True)
result = bench.run()
```

### auto_optimizer.py / optimization_loop.py

自动化优化迭代器：

```python
from benchmarks.optimization_loop import run_all_optimizations

results = run_all_optimizations()
```

## 性能数据

| 测试项 | 吞吐量 |
| --- | --- |
| RuleEngine 单次匹配 | ~250,000 ops/s |
| RuleEngine 批量匹配 (1000条) | ~2,600 ops/s |
| IdempotencyStore 批量 (1000条) | ~3,000 ops/s |
| RateLimiter 批量检查 (1000条) | ~3,300 ops/s |

## 添加新基准测试

在 `benchmark.py` 中添加：

```python
def benchmark_my_module():
    from corecore import MyModule
    module = MyModule()
    def run():
        module.process(data)
    return run

print("\n[N/M] MyModule 操作...")
results["my_module"] = print_benchmark_result(
    benchmark("MyModule 操作", benchmark_my_module())
)
```
