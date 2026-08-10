# tests — 测试

## 目录结构

```
tests/
├── unit/          # 单元测试（按被测代码包划分）
├── integration/   # 端到端（YAML 加载 / 闭环）
├── contract/      # 契约测试（序列化兼容 + Protocol 检查）
├── concurrency/   # 并发测试（asyncio 竞态）
└── benchmark/    # 性能基线
```

## 运行

```bash
# pytest 直接运行
pytest tests
pytest tests/unit
pytest tests/integration
pytest tests/contract
pytest tests/concurrency

# PowerShell 入口（推荐）
.\tools\testing\test.ps1
.\tools\testing\coverage.ps1
```

## pytest 标记

| 标记 | 含义 |
| --- | --- |
| `contract` | 序列化兼容 + Protocol 检查 |
| `concurrency` | asyncio 竞态测试 |
| `integration` | YAML / 派发 / Saga 全链路 |
| `benchmark` | pytest-benchmark 性能测试 |

## 推荐流程

1. 快速验证：`.\tools\testing\test.ps1 -q`
2. 检查覆盖率：`.\tools\testing\coverage.ps1`
3. 提交前门禁：`.\tools\quality\check.ps1`
