# tests — 测试

## 运行

```bash
pytest tests                                # 全部（默认排除 benchmark）
pytest tests/unit                           # 单元
pytest tests/integration                    # 集成
pytest tests/contract                       # 契约
pytest tests/concurrency                    # 并发 / 竞态
pytest tests -m benchmark --benchmark-min=10   # 性能基线（nightly）
pytest tests -m "contract or concurrency"   # 多类并行
```

## 目录

```
tests/
├── unit/                    # 单元测试（模块级，按被测代码包划分）
│   ├── corepkg/             # corepkg（contracts / crosscutting / orchestration）
│   ├── adapters/            # adapters（messaging / persistence / workflows）
│   ├── features/            # features（order / schedule）
│   ├── app/                 # app 容器
│   ├── asserts.py           # 单元测试断言辅助
│   └── conftest.py
├── integration/             # 端到端（YAML 加载 / 闭环）
│   ├── asserts.py
│   └── conftest.py
├── contract/                # 契约（跨边界不变量）
│   ├── asserts.py           # contract 私有断言，不依赖 unit/
│   ├── test_public_api_surface.py    # 跨领域（corepkg + app）
│   └── corepkg/             # corepkg 子目录——镜像 unit/core
│       ├── test_envelope_contract.py
│       ├── test_intent_contract.py
│       └── test_protocol_runtimecheck.py
├── concurrency/             # 并发 / 竞态（按 hot path 划分）
│   └── corepkg/             # corepkg 子目录——镜像 unit/core
│       └── test_apply_intents_concurrency.py
└── benchmark/               # 性能基线（pytest-benchmark）
    └── corepkg/             # corepkg 子目录——镜像 unit/core
        └── test_serialization_benchmark.py
```

### 目录结构的设计原则

三个目录（`contract/` / `concurrency/` / `benchmark/`）**镜像 `unit/` 的纵向（按被测代码包）划分**，在 `corepkg/` 子目录下放测 corepkg 的测试。预留 `adapters/` 子目录给未来的 adapter 层测试（当前无文件）。

- 顶层（如 `tests/contract/test_public_api_surface.py`）：保留**跨领域**契约——同时覆盖多个代码包。
- `corepkg/` 子目录：与 `unit/corepkg/{contracts,crosscutting,orchestration}` 一一对应。

`asserts.py` 留在 `tests/contract/` 顶层作为跨子目录共享——contract 目录独立、不依赖 `unit/asserts.py`。

## 关键测试

| 文件 | 覆盖 |
| --- | --- |
| `unit/corepkg/test_handler.py` | @handler 装饰器 / collect_intents / dispatch |
| `unit/corepkg/test_command_bus.py` | CommandBus 注册 / dispatch / fan-out |
| `unit/corepkg/orchestration/test_saga.py` | Saga.run / 逆序补偿 / 状态持久化 |
| `unit/corepkg/crosscutting/pillars/test_rate_limit.py` | SlidingWindowRateLimiter |
| `unit/corepkg/crosscutting/test_plugin.py` | PluginManifest 解析 / trusted import |
| `unit/corepkg/test_msgspec_roundtrip.py` | msgspec Struct roundtrip + Intent Literal 集合（mutmut 指向路径） |
| `unit/app/test_app.py` | App.from_yaml / register_handler / dispatch 全链路 |
| `unit/features/test_use_cases.py` | OrderUseCase / ScheduleUseCase 业务逻辑 |
| `concurrency/corepkg/test_apply_intents_concurrency.py` | apply_intents asyncio.gather / TaskGroup 并发 |
| `contract/test_public_api_surface.py` | corepkg / app README 公共符号必须真实可导入 |
| `contract/corepkg/test_protocol_runtimecheck.py` | `@runtime_checkable` Protocol 实例层校验 |
| `contract/corepkg/test_frozen_literal_boundary.py` | msgspec Struct frozen + IntentKind Literal 集合 |
| `benchmark/corepkg/test_serialization_benchmark.py` | Envelope msgspec encode / decode / roundtrip 微基准 |
| `integration/test_yaml_load.py` | YAML 闭环（source → handler → peer） |

## SDK 依赖

`alibabacloud_dingtalk` / `polars` 等重依赖未装时,与 SDK/polars 直接耦合的测试（`tests/unit/corepkg/test_peer.py`、`tests/unit/corepkg/crosscutting/pillars/test_rate_limit.py::TestYamlRateLimit/::TestDispatchRateLimit`）会整段 skip。`corepkg` 自身的纯单元测试、`contracts/`、`crosscutting/pillars/test_otel_trace.py` 等不依赖 SDK，可独立运行。

## 质量工具（不在 tests/ 下）

`mutmut`、Hypothesis、`pyrefly`、`import-linter`、`deptry`、`pip-audit`、`detect-secrets`、`ruff`、`pydoclint`、`codespell` 等均在 `tools/quality/` 与 `requirements-dev.txt` 内集成。`mutmut` 配置见 `pyproject.toml`，测试指向锁定 `tests/unit/corepkg/contracts/`。