# tests — 测试

## 运行

```bash
pytest tests                           # 全部（默认排除 benchmark）
pytest tests/unit                      # 单元
pytest tests/integration               # 集成
pytest tests/contract                  # 契约
pytest tests/concurrency               # 并发 / 竞态
pytest tests -m benchmark --benchmark-min=10   # 性能基线（nightly）
pytest tests -m "contract or concurrency"      # 多类并行
```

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

- `contract/` / `concurrency/` / `benchmark/` 目录镜像 `unit/` 的纵向划分
- 顶层（如 `tests/contract/test_public_api_surface.py`）：保留跨领域契约
- `asserts.py` 留在各目录顶层作为共享断言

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


## SDK 依赖

`alibabacloud_dingtalk` / `polars` 等未装时，部分测试会 skip。纯单元测试、`contracts/` 等不依赖 SDK，可独立运行。

## 质量工具

`mutmut`、Hypothesis、`pyrefly`、`import-linter`、`deptry`、`ruff`、`pydoclint` 等集成在 `tools/quality/`。