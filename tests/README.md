# tests — 测试

> **入口约定**：本仓库优先使用 `tools/testing/test.ps1`（仅 pytest）
> 与 `tools/testing/coverage.ps1`（pytest + pytest-cov）作为测试入口。
> 它们会解析项目根并启用 `.venv`，因此可以从任意当前目录调用。
> 下文的 `pytest` 命令可直接在本地开发环境使用，CI 与门禁请使用上述 PowerShell 入口。

## 运行

```bash
# 测试运行（pytest）
pytest tests                           # 全部（默认排除 benchmark）
pytest tests/unit                      # 单元
pytest tests/integration               # 集成
pytest tests/contract                  # 契约
pytest tests/concurrency               # 并发 / 竞态
pytest tests -m benchmark --benchmark-min=10   # 性能基线（nightly）
pytest tests -m "contract or concurrency"      # 多类并行

# 等价的 PowerShell 入口（推荐在 Windows / CI 中使用）
.\tools\testing\test.ps1
.\tools\testing\test.ps1 -Path tests\unit\features -q
.\tools\testing\coverage.ps1
```

| 入口脚本 | 用途 | 关键行为 |
| --- | --- | --- |
| `tools/testing/test.ps1` | 纯 pytest | 透传剩余参数，固定使用 `.venv\Scripts\python.exe`，缓存 `HYPOTHESIS_STORAGE_DIRECTORY` |
| `tools/testing/coverage.ps1` | pytest + pytest-cov | 复用 `tools/quality/.coveragerc`，覆盖数据写到 `.cache/coverage/.coverage`，HTML 报告写到 `.cache/coverage/html/` |

## 目录

```
tests/
├── unit/              # 单元测试（按被测代码包划分）
├── integration/       # 端到端（YAML 加载 / 闭环）
├── contract/          # 契约（跨边界不变量）
├── concurrency/       # 并发 / 竞态
└── benchmark/         # 性能基线
```

### 设计原则

- `contract/` / `concurrency/` / `benchmark/` 目录镜像 `unit/` 的纵向划分。
- 顶层（如 `tests/contract/test_public_api_surface.py`）：保留跨领域契约。
- `asserts.py` 留在各目录顶层作为共享断言。
- `pytest.ini` 中默认 `--cache-dir=.cache/pytest --benchmark-storage=.cache/benchmarks`，
  所有生成物都集中在 `.cache/` 下，被 Git 忽略。

## 关键测试


| 覆盖范围                 | 说明                             |
| -------------------- | ------------------------------ |
| `@handler` 装饰器       | Intent 收集与分发                   |
| CommandBus           | 注册 / dispatch / fan-out        |
| Saga                 | 逆序补偿 / 状态持久化                   |
| RateLimiter          | SlidingWindow 限流               |
| PluginManifest       | 解析 / trusted import            |
| msgspec roundtrip    | Struct 序列化 + Intent Literal 集合 |
| App 全链路              | YAML → handler → peer 闭环       |
| 并发安全                 | asyncio.gather / TaskGroup 并发  |
| 公共 API 表面            | corepkg / app 符号可导入性           |
| `@runtime_checkable` | Protocol 实例层校验                 |
| 性能基线                 | Envelope encode / decode 微基准   |


## 标记

`pytest.ini` 中定义了如下标记，使用 `pytest -m <marker>` 或
`.\tools\testing\test.ps1 -m <marker>` 进行过滤：

| 标记           | 含义                                       |
| ------------ | ---------------------------------------- |
| `contract`   | 序列化兼容 + Protocol 运行时检查 + 公共 API 表面契约     |
| `concurrency` | asyncio 竞态测试，可能在慢速运行器上出现 flaky           |
| `integration`| YAML / 派发 / Saga 全链路集成场景                  |
| `benchmark`  | pytest-benchmark 性能测试，**仅 nightly job 执行** |

## SDK 依赖

`alibabacloud_dingtalk` / `polars` 等未装时，部分测试会 skip。纯单元测试、`contracts/` 等不依赖 SDK，可独立运行。
建议在 CI 中预先安装 `requirements-dev.txt` 以获得完整覆盖；离线开发时
可以只跑 `tests/unit` 与 `tests/contract`，因为它们不需要 SDK。

## 质量工具

`mutmut`、Hypothesis、`pyrefly`、`import-linter`、`deptry`、`ruff`、`pydoclint` 等集成在 `tools/quality/`。
提交前的标准流程：

1. `.\tools\testing\test.ps1 -q` 快速验证单元测试；
2. `.\tools\testing\coverage.ps1` 检查 branch coverage ≥ 70%；
3. `.\tools\quality\check.ps1` 跑完整质量门禁。