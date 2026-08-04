# 统一事件总线 (new_ding v8)

> 钉钉 + ERP + 定时事件 → 统一消息总线 → 一套规则 → 一组 handler → 同时向 bot / ERP 发送回复

## 项目简介

第三方消息（钉钉群机器人、企业 ERP WebSocket、内网定时 tick）统一汇入 **Envelope**，由 `Rule` 引擎匹配注册的 **Handler**，handler 返回 **Intent**（声明式意图），由 **App** 统一 fan-out 到任意 **Peer**（钉钉 bot、企业 ERP）。

整个仓库由四层组成：

- **Platform（`corepkg/`）** — 纯数据结构 + 运行时抽象，无 SDK 依赖。
- **Adapters（`adapters/`）** — `corepkg` 定义的所有 Protocol 的真实实现（钉钉 / ERP / 爬虫 / 数据库 / 存储 / Saga）。
- **App（`app/`）** — 装配入口：把 sources、peers、handlers、deps、pillars 装在一起并驱动 dispatch。
- **Features（`features/`）** — 业务代码（订单 / 排班 …），只依赖 Platform + Adapters + App。

下层可以依赖上层吗？**不可以**。`corepkg` 不依赖 `adapters`、`app`、`features`；`adapters` 不依赖 `features`；`features` 不依赖 `app` 的内部实现。架构门禁由 `tools/quality/importlinter.ini` 强制。

**核心特性**：

- **统一消息模型**（`Envelope` / `msgspec.Struct`，frozen + kw_only）
- **声明式 Intent 体系**（`send_text` / `send_image` / `send_file` / `audit_log` / `remember` / `raise_command` / `call_workflow`）
- **可插拔横切关注点**（Pillar：`trace` / `guard` / `audit` / `topic` / `workflow` / `classifier` / `match`）
- **Saga 流程编排**（多步事务 + 失败补偿，存于 DuckDB）
- **CommandBus 命令总线**（跨组件命令式触发）
- **Rust 高性能扩展**（`corecore`：RuleEngine、IdempotencyStore、RateLimiter、CircuitBreaker、Envelope 序列化）
- **双序列化后端**（`msgspec` JSON / 可选 FlatBuffers）
- **Phi Accrual 健康监控** + Go `watchdog` 两级守护

## 系统总览

```
┌──────────────────────────────────────────────────────────────────┐
│                         Python 代码                                │
│   corepkg/                adapters/           app/      features/  │
│   ├── contracts/         ├── crawlers/        App       ├── order/ │
│   ├── runtime/           ├── database/        Factories └── sched │
│   ├── crosscutting/      ├── messaging/                                │
│   ├── orchestration/     ├── scheduler/                                │
│   └── storage/           ├── storage/                                  │
│                          └── workflows/                                │
│   corepkg 内的 envelope / idempotency / resilience /                │
│   rate_limit / token_bucket 直接 `import corecore`                    │
└─────────────────────────────┬────────────────────────────────────────┘
                              │ FFI (PyO3)
                              ▼
┌──────────────────────────────────────────────────────────────────┐
│            corecore (必选 Rust 扩展，pip install -e ./corecore)   │
│   corecore/src/                                                     │
│   ├── lib.rs                  # PyO3 模块入口                       │
│   ├── rule_engine.rs          # AC 自动机 + LRU 缓存                │
│   ├── idempotency.rs          # parking_lot + DashMap              │
│   ├── rate_limiter.rs         # 滑动窗口限流器                       │
│   ├── token_bucket.rs         # 令牌桶限流器                         │
│   ├── circuit_breaker.rs      # tokio 异步状态机                    │
│   ├── envelope.rs             # serde_json / FlatBuffers           │
│   ├── flatbuffers_serde.rs    # 可选 FlatBuffers 后端               │
│   └── utils/                  # lru + time（单调时钟）               │
│   编译失败时上述模块直接抛 RuntimeError，无 Python 回退             │
└──────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────┐
│                    进程守护（Go watchdog）                           │
│   watchdog/                                                         │
│   ├── process.go / process_windows.go  # 跨平台进程管理              │
│   ├── probe.go / health.go             # HTTP 探针                  │
│   ├── backoff.go                       # 指数退避                    │
│   └── config.go                        # 读取 watchdog.json          │
│   探测 :8081/health/ready，失败退避重启 Python                       │
└──────────────────────────────────────────────────────────────────┘
```

---

## 快速开始

### 1. 环境要求

- **Python**: 3.12（精确匹配，`tools/quality/check.ps1` 硬要求）
- **Rust**: stable（必选，用于编译 `corecore` 扩展）
- **Go**: stable（用于编译 `watchdog`，可选；裸跑可不用）
- **操作系统**: Windows / Linux / macOS

### 2. 安装

```bash
git clone <repo-url>
cd new_ding
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt

# 开发、测试和静态分析环境
pip install -r requirements-dev.txt

# 构建 Rust 扩展（必选，corepkg 性能关键模块依赖 corecore；无 Python 回退）
cd corecore
maturin develop --release
cd ..

# 构建 watchdog（可选）
cd watchdog
go build -o watchdog.exe .
cd ..
```

### 3. 配置

```bash
# Windows
copy configs\app.yaml.example configs\app.yaml
# Linux/macOS
# cp configs/app.yaml.example configs/app.yaml
```

`configs/app.yaml` 示例：

```yaml
app:
  # 消息发送目标（必须）
  peers:
    - kind: bot
      name: default
      app_key: ${DINGTALK_APP_KEY}        # 推荐使用环境变量
      app_secret: ${DINGTALK_APP_SECRET}  # pragma: allowlist secret
      robot_code: ${DINGTALK_ROBOT_CODE}
      conversation_windows:
        default: ${DINGTALK_CONVERSATION_ID}
      webhooks:
        default: https://your.webhook/hook

  # 消息来源（必须）
  sources:
    - kind: dingtalk
      name: default
      app_key: ${DINGTALK_APP_KEY}
      app_secret: ${DINGTALK_APP_SECRET}  # pragma: allowlist secret

    - kind: tick
      name: tick
      ticks:
        - id: morning
          at: "08:00"
          env_type: job.morning

  # 启用的 handler 模块
  handlers:
    - features.order.handlers
    - features.schedule.handlers

  # 依赖注入工厂
  deps:
    - name: order_usecase
      factory: app.factories.make_order_usecase
    - name: schedule_usecase
      factory: app.factories.make_schedule_usecase

  # 横切 Pillar 配置
  pillars:
    topic_router:
      enabled: true
    rate_limit:
      max_per_minute: 30
      kind: sliding_window        # 或 token_bucket
    serialization:
      storage_format: json       # 或 flatbuffers（需要 corecore 启用 feature）

  # 健康监控
  health_monitor:
    enabled: true
    self_node_id: "middleware"
    health_port: 8081
    phi_threshold: 8.0
    check_interval: 5.0
    peers:
      - name: erp_primary
        host: "{{ERP_HOST}}"
        health_port: 8080
        restart_command: "ssh user@{{ERP_HOST}} 'systemctl restart erp-service'"
```

完整配置 Schema 见：

- `app/schemas.py` — Pydantic schema
- `configs/schema/app.cue` — CUE schema（与 `app/schemas.py` 保持同步）

### 4. 启动

```bash
python main.py --config configs/app.yaml
```

入口在 [`main.py`](main.py)：先解析 `--config`、初始化日志，再走 `App.from_yaml(config).run()`。`SIGINT` / `SIGTERM` 都会触发优雅退出。

### 5. 测试与质量检查

> 脚本会自动从 `tools/` 解析仓库根，并使用 `.venv\Scripts\python.exe`。
> 因此可以在任意当前目录下调用。`.cache/` 下的生成物均被 Git 忽略。

```powershell
# 测试入口
.\tools\testing\test.ps1                                # 全套测试（默认排除 benchmark）
.\tools\testing\test.ps1 -Path tests\unit\corepkg       # 仅运行指定目录
.\tools\testing\test.ps1 -k handler -m "not benchmark"   # 按关键字 + 标记过滤
.\tools\testing\test.ps1 -x -q                          # 失败即停 + 简洁输出

# 覆盖率入口（HTML 写入 .cache\coverage\html）
.\tools\testing\coverage.ps1
.\tools\testing\coverage.ps1 -Path tests\contract

# 统一质量门禁（静态分析 + 测试 + 安全 + 可选变异测试 + Go watchdog）
.\tools\quality\check.ps1
.\tools\quality\check.ps1 -SkipAudit
.\tools\quality\check.ps1 -SkipMutation
.\tools\quality\check.ps1 -SkipHeavy
```

各脚本细节、参数语义与缓存位置见：

- [`tests/README.md`](tests/README.md) — 测试组织、标记、契约与并发约定
- [`tools/README.md`](tools/README.md) — `tools/quality` 与 `tools/testing` 完整说明
- [`tools/quality/check.ps1`](tools/quality/check.ps1) 顶部注释 — 退出码与开关选项

---

## 核心概念

### 1. Envelope — 统一消息体

```python
from corepkg.contracts.envelope import Envelope, SourceRef, SourceKind

env = Envelope(
    type="dingtalk.message",
    text="/订单 12345",
    source=SourceRef(kind=SourceKind.DINGTALK, name="ops_bot"),
    sender_id="user_001",
    sender_name="Alice",
)
```

### 2. Handler — 消息处理函数

```python
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler


@handler(
    name="order_query",                       # 唯一名
    rules=[RegexRule(r"^/订单\s+(\S+)")],      # 匹配规则
    send_to=[Target(kind="bot", name="default")],
    priority=10,
)
async def order_query(env, send, *, order_usecase):
    order_id = env.match.group(1)
    result = await order_usecase.query(order_id, env.sender_name or "同学")
    return [send_text(result.content)]
```

**Handler 签名要求**：

- 必须 `async def`
- 前两个位置参数必须是 `env` 和 `send`
- 依赖注入通过 kw-only 参数（`*,` 之后）

### 3. Intent — 声明式意图

Handler 返回 `list[Intent]`，声明"想做什么"；`App` 统一 fan-out。

```python
from corepkg.contracts.intent import (
    send_text, send_image, send_file,
    audit_log, remember, raise_command, call_workflow,
)

send_text("hello", target=Target(kind="bot", name="default"))
send_image("https://example.com/image.png")
audit_log("order.queried", order_id="12345")
call_workflow("order_process", env.content)   # 触发 @workflow
```

### 4. Workflow — 多步业务流（@workflow + Saga）

```python
from corepkg.orchestration import workflow, Step


@workflow(name="order_process")
class OrderProcess:
    step_validate = Step(
        name="validate",
        run=lambda env: validate_order(env),
        compensate=lambda env, result: rollback_order(env),
    )
    step_charge = Step(
        name="charge",
        run=lambda env: charge_payment(env),
        compensate=lambda env, result: refund_payment(env),
    )
```

业务 handler 返回 `call_workflow("order_process", env.content)` 即可触发。Saga 失败时按逆序补偿。运行时数据通过 `adapters/workflows/DuckDbSagaStore` 落盘（详见 [`adapters/workflows/README.md`](adapters/workflows/README.md)）。

### 5. App — 应用容器

```python
from app import App

app = App()
app.register_source(your_source)
app.register_peer(your_peer)
app.register_handler(order_query)
app.register_dep(order_usecase=OrderUseCase(InMemoryOrderRepository()))

await app.run()  # 阻塞直到 SIGINT/SIGTERM
```

或从 YAML 装配：

```python
app = App.from_yaml("configs/app.yaml")
asyncio.run(app.run())
```

`App` 实例方法：`register_source / register_peer / register_handler / register_dep / register_dep_force / install_pillar / install_command / validate_configuration / configure_health_monitor`。
完整构造参数表见 [`app/README.md`](app/README.md)。

---

## 项目结构

```
new_ding/
├── corepkg/                       # Platform — 纯数据结构 + 运行时抽象（无 SDK）
│   ├── contracts/                 #   Envelope / Rule / Intent / SemanticTopic / Command
│   ├── runtime/                   #   EventBus / Handler / Matching / Sender / Source / Peer
│   ├── crosscutting/              #   Container + Pillar Protocol + Plugin
│   ├── orchestration/             #   Workflow + Saga + Step
│   ├── storage/                   #   EnvelopeStorageAdapter（Storage 协议适配层）
│   └── serialization.py           #   msgspec 序列化抽象
│
├── corecore/                      # 必选 Rust 扩展（envelope / idempotency / resilience / rate_limit / token_bucket / circuit_breaker / rule_engine）
│   ├── src/
│   │   ├── lib.rs                 #     PyO3 模块入口
│   │   ├── rule_engine.rs         #     AC 自动机 + LRU
│   │   ├── idempotency.rs         #     parking_lot + DashMap
│   │   ├── rate_limiter.rs        #     滑动窗口
│   │   ├── token_bucket.rs        #     令牌桶
│   │   ├── circuit_breaker.rs     #     tokio 异步状态机
│   │   ├── envelope.rs            #     serde_json / FlatBuffers
│   │   ├── flatbuffers_serde.rs   #     FlatBuffers 后端
│   │   └── utils/                 #     lru + time
│   ├── tests/                     #   Python 端跨后端测试
│   ├── benchmarks/                #   benchmark.py / profiler.py / auto_optimize.py
│   ├── Cargo.toml
│   └── pyproject.toml
│
├── adapters/                      # Adapters — 协议实现层（不依赖 features）
│   ├── crawlers/                  #   外部网页爬虫（Crawlee 风格 Registry）
│   │   ├── base/                  #     errors / config / registry / metrics / rate_limiter /
│   │   │                          #     page_pool / browser_instance / lifecycle / crawler / factory
│   │   ├── dispatch.py            #     DispatchCrawler（已注册）
│   │   └── reports.py             #     ReportDownloader（已注册）
│   ├── database/                  #   MySqlClient / PostgreSqlClient + Hook + Metrics
│   ├── messaging/                 #   钉钉 Bot / DingtalkStream / ERP WebSocket
│   ├── scheduler/                 #   TickSource / IntervalSource + Manager + Persistence + Metrics
│   ├── storage/                   #   MemoryCache / TtlCache / JsonFileStorage / SnapshotStore
│   └── workflows/                 #   SagaStore + SagaHistory + SagaNotifier
│
├── app/                           # App — 装配入口
│   ├── __init__.py                #   App + 事件门面 re-export
│   ├── _container.py              #   Container + App 实现
│   ├── _msgspec_serializer.py     #   msgspec 序列化适配
│   ├── schemas.py                 #   Pydantic 配置 schema
│   ├── config_loader.py           #   YAML 装配
│   ├── cue_loader.py              #   CUE schema 验证
│   ├── factories.py               #   依赖注入工厂
│   └── errors.py                  #   ConfigLoadError
│
├── features/                      # Features — 业务代码
│   ├── order/                     #   订单（query / submit / issue / help）
│   └── schedule/                  #   排班（oncall / urgent / swap）
│
├── monitoring/                    # Streamlit 实时监控面板
│   ├── main.py                    #   入口
│   ├── components/                #   可复用 UI 组件
│   └── pages/                     #   概览 / 健康 / Handler / 事件 / 日志
│
├── watchdog/                      # Go 进程看门狗（探测 /health/ready → 退避重启）
│   ├── process.go / process_windows.go
│   ├── probe.go / health.go
│   └── backoff.go
│
├── configs/                       # 配置
│   ├── app.yaml.example
│   ├── watchdog.json
│   └── schema/app.cue             # CUE schema
│
├── tests/                         # 测试
│   ├── unit/                      #   单元测试
│   ├── integration/               #   集成测试
│   ├── contract/                  #   契约测试
│   ├── concurrency/               #   并发测试
│   └── benchmark/                 #   基准测试
│
├── tools/                         # 开发与质量工具
│   ├── testing/                   #   test.ps1 / coverage.ps1
│   └── quality/                   #   check.ps1 / mutation_gate.ps1 / ruff.toml / pyrefly.toml ...
│
├── pyproject.toml
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
├── main.py                        # 启动入口
└── README.md
```

### 目录职责

| 目录 | 职责 | 稳定性 |
| --- | --- | --- |
| `corepkg/contracts/` | 纯数据结构（Envelope / Rule / Intent / SemanticTopic） | ★★★ |
| `corepkg/runtime/` | 运行时抽象（EventBus / Handler / Sender / Source / Peer） | ★★★ |
| `corepkg/crosscutting/` | 横切关注点（Pillar Protocol + Container + Plugin） | ★★☆ |
| `corepkg/orchestration/` | Saga / Workflow 编排 | ★★☆ |
| `corepkg/storage/` | Storage 协议适配层（EnvelopeStorageAdapter） | ★★☆ |
| `corecore/src/` | 必选 Rust 扩展（envelope / idempotency / rate_limit / token_bucket / circuit_breaker / rule_engine + 可选 FlatBuffers） | ★★☆ |
| `adapters/crawlers/` | 外部网页爬虫（Crawlee 风格 Registry） | ★★☆ |
| `adapters/database/` | MySQL / PostgreSQL 客户端 | ★★☆ |
| `adapters/messaging/` | 钉钉 Bot / Stream / ERP WebSocket | ★★☆ |
| `adapters/scheduler/` | Tick / Interval + 持久化 + 指标 | ★★☆ |
| `adapters/storage/` | MemoryCache / TtlCache / JsonFileStorage / SnapshotStore | ★★☆ |
| `adapters/workflows/` | SagaStore + SagaHistory + SagaNotifier | ★★☆ |
| `app/` | 装配入口（App / Container / Factory） | ★★☆ |
| `features/` | 业务代码（order / schedule） | ★☆☆ |
| `monitoring/` | Streamlit 监控面板 | ★★☆ |
| `watchdog/` | Go 进程看门狗 | ★★☆ |
| `tests/` | 单元 / 集成 / 契约 / 并发 / 基准 | — |
| `tools/` | 质量检查配置和测试执行入口 | — |

子模块详解：

- [`corepkg/README.md`](corepkg/README.md) — Platform 总览
- [`corepkg/GUIDE.md`](corepkg/GUIDE.md) — 新人入门指南
- [`corepkg/contracts/README.md`](corepkg/contracts/README.md)
- [`corepkg/runtime/README.md`](corepkg/runtime/README.md)
- [`corepkg/crosscutting/README.md`](corepkg/crosscutting/README.md)
- [`corepkg/orchestration/README.md`](corepkg/orchestration/README.md)
- [`corecore/README.md`](corecore/README.md) — Rust 扩展
- [`adapters/README.md`](adapters/README.md) — Adapters 总览
- [`adapters/crawlers/README.md`](adapters/crawlers/README.md) + [`base/`](adapters/crawlers/base/README.md)
- [`adapters/database/README.md`](adapters/database/README.md)
- [`adapters/messaging/README.md`](adapters/messaging/README.md)
- [`adapters/scheduler/README.md`](adapters/scheduler/README.md)
- [`adapters/storage/README.md`](adapters/storage/README.md)
- [`adapters/workflows/README.md`](adapters/workflows/README.md)
- [`app/README.md`](app/README.md) — 装配入口
- [`features/README.md`](features/README.md) — 业务代码
- [`monitoring/README.md`](monitoring/README.md) — Streamlit 面板
- [`watchdog/README.md`](watchdog/README.md) — Go 看门狗
- [`tools/README.md`](tools/README.md) — 测试与质量工具
- [`tests/README.md`](tests/README.md) — 测试组织

---

## Pillar 横切关注点

Pillar 是可插拔的横切关注点，在 `Container`（组合根）中注册。`Container` 支持的 pillar 名（白名单）：`match / trace / guard / audit / topic / workflow / classifier`。

| Pillar | 用途 | 默认实现 |
| --- | --- | --- |
| `trace` | 全链路追踪（begin / record / end） | `TraceStore`（落盘 `logs/traces/`）/ `OTelTracePillar` |
| `guard` | 限流 / 鉴权 / 敏感词 | `SlidingWindowRateLimiter`（`kind=sliding_window`）/ `TokenBucketRateLimiter` |
| `audit` | 订阅 `IntentRaised` / `HandlerFailed`，落审计日志 | `AuditLogger` |
| `topic` | 基于 `SemanticTopic` 的 handler 预筛 | `TopicRouterPillar` |
| `workflow` | Saga 流程入口 | `WorkflowPillar`（注入默认实现） |
| `classifier` | LLM / 规则的意图分类 | `RegexClassifier`（`App(use_router_hook=True)` 启用） |
| `match` | handler 匹配前的过滤钩子 | — |

`Container.install(...)` 自动把 `PillarContext(bus, peers, deps, trace)` 注入到实现 `AutoInjectable` 协议的 Pillar 中；`AuditPillar` 额外自动调用 `register(bus)`。详见 [`corepkg/crosscutting/pillar.py`](corepkg/crosscutting/pillar.py) 与 [`corepkg/crosscutting/README.md`](corepkg/crosscutting/README.md)。

---

## 序列化层

默认 `msgspec` JSON；可选 FlatBuffers（需要 `corecore` 启用 feature）。配置：

```yaml
pillars:
  serialization:
    storage_format: "json"     # 或 "flatbuffers"
    log_format: false
```

| 格式 | 说明 | 性能 | 依赖 |
| --- | --- | --- | --- |
| JSON | msgspec（默认） | 中等 | 无 |
| FlatBuffers | 二进制 | 高 | `corecore` 启用 `--features flatbuffers` |

启用 FlatBuffers：

```bash
cd corecore
cargo build --features flatbuffers
maturin develop --features flatbuffers
```

---

## 质量检查与测试工具

开发工具统一放在 `tools/` 下，脚本会自动定位项目根目录并使用 `.venv`，可从项目内任意位置调用。详见 [`tools/README.md`](tools/README.md)。

### 静态分析

```powershell
.\tools\quality\check.ps1
```

统一运行 Ruff 全量规则、Pyrefly strict 类型门禁、Import Linter 架构门禁、Deptry、pytest + pytest-cov、mutmut、pip-audit、detect-secrets、Pydoclint 与 Codespell。门禁固定 Python 3.12，要求 branch coverage 不低于 70.0%；Pyrefly 是唯一类型硬门禁。

退出码：

- `0` — 全部通过
- `1` — 至少一项失败
- `2` — 环境前置条件不满足

跳过开关：`-SkipAudit`（跳过 CVE 审计）/ `-SkipMutation`（跳过变异测试）/ `-SkipHeavy`（跳过变异 + typeguard）。

### 测试与覆盖率

```powershell
.\tools\testing\test.ps1
.\tools\testing\test.ps1 -Path tests\unit\corepkg -q
.\tools\testing\coverage.ps1
```

Pytest 缓存写入 `.cache/pytest/`，覆盖率数据与 HTML 报告写入 `.cache/coverage/`。这些生成物均由 Git 忽略。`test.ps1` 只调用 pytest；`coverage.ps1` 在此基础上追加 `--cov-*` 选项，门槛为 branch coverage ≥ 70.0%。

### 推荐工作流

```powershell
# 1. 先用快速测试入口验证当前改动
.\tools\testing\test.ps1 -Path tests\unit\<your_pkg> -q

# 2. 验证整体覆盖率仍达门禁
.\tools\testing\coverage.ps1

# 3. 提交前跑完整质量门禁
.\tools\quality\check.ps1
```

---

## 开发指南

### 新增一个 Handler

1. 在 `features/<feature>/handlers/` 下创建文件：

```python
# features/order/handlers/notify.py
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler


@handler(
    name="order_notify",
    rules=[RegexRule(r"^/通知\s+(\S+)")],
    send_to=[Target(kind="bot", name="default")],
    priority=10,
)
async def order_notify(env, send, *, order_usecase):
    order_id = env.match.group(1)
    result = await order_usecase.notify(order_id)
    return [send_text(result.content)]
```

2. 在配置文件中注册（整个 `handlers` 包会被 `importlib` 加载）：

```yaml
handlers:
  - features.order.handlers
  - features.schedule.handlers
```

### 新增一个 Workflow

业务出现"多步原子事务 + 失败补偿"时，把 handler 中的业务拆成 `@workflow` 类：

```python
from corepkg.orchestration import workflow, Step


@workflow(name="order_process")
class OrderProcess:
    step_validate = Step(name="validate", run=..., compensate=...)
    step_charge = Step(name="charge", run=..., compensate=...)
    step_ship = Step(name="ship", run=..., compensate=...)
```

在 handler 中触发：

```python
from corepkg.contracts.intent import call_workflow

return [call_workflow("order_process", env.content)]
```

Saga 运行状态走 `adapters/workflows/DuckDbSagaStore` 持久化（多 worker 并发安全）。

### 依赖注入

```python
# 方式 1: 直接值
app.register_dep(order_usecase=OrderUseCase(repo))

# 方式 2: 工厂函数
app.register_dep(order_usecase=make_order_usecase())
```

在 YAML 中配置工厂：

```yaml
deps:
  - name: order_usecase
    factory: app.factories.make_order_usecase
```

### 使用 Pillar

Pillar 提供横切功能，无需修改核心代码：

```python
app = App(use_rate_limit=True, rate_limit_max_per_minute=30)
app.install_pillar(guard=MyCustomGuard())
```

### Plugin 机制

通过 `corepkg/crosscutting/plugin.py` 的 `load_plugin` / `install_plugin` 装载第三方插件：

```python
from corepkg.crosscutting.plugin import load_plugin, install_plugin

manifest = load_plugin("plugins/my_plugin/manifest.json")
install_plugin(app, manifest)
```

`trusted=True` 的插件可以覆盖 Pillar。

---

## 健康监控

基于 **Phi Accrual 故障检测**，监控对端节点健康状态。详见 [`corepkg/runtime/health_monitor.py`](corepkg/runtime/health_monitor.py)。

### φ 值含义

| φ 值 | 含义 |
| --- | --- |
| φ < 4 | 正常 |
| 4 ≤ φ < 8 | 可疑 |
| φ ≥ 8 | **确认死亡**（99.9999% 置信） |

### 配置

```yaml
health_monitor:
  enabled: true                    # 注意：App() 构造函数默认 False
  self_node_id: "middleware"
  health_port: 8081
  phi_threshold: 8.0
  check_interval: 5.0
  peers:
    - name: erp_primary
      host: "{{ERP_HOST}}"
      health_port: 8080
      restart_command: "ssh user@{{ERP_HOST}} 'systemctl restart erp-service'"
```

### 健康检查端点

| 端点 | 说明 |
| --- | --- |
| `GET /health/live` | 存活检查（事件循环能响应） |
| `GET /health/ready` | 就绪检查（`AppLifecycle == READY`） |
| `GET /health` | watchdog 探针的语义别名 |

### Streamlit 监控面板

[`monitoring/`](monitoring/) 提供 Streamlit 实时面板：

```bash
pip install -r requirements-monitoring.txt
streamlit run monitoring/main.py
# 浏览器打开 http://localhost:8501
```

页面：概览 / 健康 / Handler / 事件流 / 日志。详见 [`monitoring/README.md`](monitoring/README.md)。

### Go watchdog 两级守护

[`watchdog/`](watchdog/) 是独立的 Go 二进制，职责单一：**探测 `:8081/health/ready`，在 Python 崩溃时退避重启**。它本身由 NSSM（Windows）或 systemd（Linux）托管。

配置：`configs/watchdog.json`。详细字段表、部署示例、重启预算、跨平台进程隔离策略见 [`watchdog/README.md`](watchdog/README.md)。

---

## Rust 扩展 (corecore)

[`corecore/`](corecore/) 以 Rust 实现 `corepkg` 中若干性能关键模块，**没有 Python 回退**——编译失败时相关模块会直接抛 `RuntimeError`。完整覆盖范围：

| Python 入口 | Rust 模块 | 说明 |
| --- | --- | --- |
| `corepkg.contracts.envelope_corecore` | `envelope` / `flatbuffers_serde` | 信封序列化（serde_json + 可选 FlatBuffers） |
| `corepkg.runtime.idempotency` | `idempotency` | 幂等存储（parking_lot + DashMap） |
| `corepkg.runtime.resilience` | `circuit_breaker` | 熔断器（tokio 异步状态机） |
| `corepkg.crosscutting.pillars.rate_limit` | `rate_limiter` | 滑动窗口限流 |
| `corepkg.crosscutting.pillars.token_bucket` | `token_bucket` | 令牌桶限流 |
| `corepkg.crosscutting.rule_engine` | `rule_engine` | AC 自动机 + LRU 规则匹配 |
| `adapters.database.mysql_impl` / `postgresql_impl` | `db_row_decoder` | SQL 结果集 → Polars DataFrame（5-10× dict(row)） |
| `adapters.storage.ttl_cache` | `ttl_cache` | O(1) LRU + 懒过期（替代 asyncio.Lock + 全表扫描） |
| `adapters.storage.snapshots` | `snapshot_io` | DuckDB 元数据表 Rust 直读直写 |
| `adapters.crawlers.dispatch` | `dispatch_parser` | simd-json + Polars 解析（2-3× serde_json） |
| `adapters.database.utils` | `sql_builder` | Pagination / Insert / Update / Upsert SQL 字符串构造 |
| `adapters.workflows.history` | `saga_batch_reader` | 1 次 SQL 取代 N+1 查询 |

各模块的内部细节（性能指标、ReDoS 防护、批量 API、调优建议）见 [`corecore/README.md`](corecore/README.md)。

### 构建

```bash
cd corecore

# 开发构建（快速）
maturin develop

# 发布构建（启用全部优化）
maturin develop --release

# 构建可分发的 wheel 包
maturin build --release

# Rust 单元测试
cargo test --release

# 启用 FlatBuffers
cargo build --features flatbuffers
maturin develop --features flatbuffers
```

> 如果忘了 `maturin develop` 直接 import `corepkg.runtime.idempotency` 等模块，会看到 `RuntimeError: corecore Rust 扩展未安装. 请运行 maturin develop…`。这不是"回退失败"，而是**预期行为**：corecore 是必选依赖。

---

## 常见问题

**Q: 为什么用 msgspec.Struct 而不是 dataclass？**

A: msgspec 比 dataclasses 快约 5-10×，且原生支持 frozen / kw_only。

**Q: Handler 应该用 `return [send_text(...)]` 还是 await `send.text()`？**

A: 两种都支持。Intent 风格更声明式，便于审计与序列化；旧风格写起来更顺。新 handler 建议 Intent 风格。

**Q: EventBus 和 Kafka / RabbitMQ 什么关系？**

A: EventBus 是**进程内**总线（`corepkg/runtime/event.py`），跨进程请用消息队列。

**Q: Saga 何时启用？**

A: 业务出现"多步原子事务 + 失败补偿"时：把步骤拆成 `@workflow(name="...")` 类（`corepkg.orchestration.workflow` / `saga`），在 handler 里返回 `call_workflow(...)` Intent。运行时数据通过 `adapters/workflows/DuckDbSagaStore` 落盘（多 worker 并发安全）。

**Q: 健康监控不生效？**

A: 检查两处配置：

1. YAML 中 `health_monitor.enabled: true`
2. 代码中 `App()` 时 `use_health_monitor=True`（默认 False）

**Q: FlatBuffers 序列化如何启用？**

A: 在 `corecore` 目录执行 `cargo build --features flatbuffers` + `maturin develop --features flatbuffers`，然后在 YAML 中配置 `pillars.serialization.storage_format: "flatbuffers"`。

**Q: 为什么 Rust 扩展加载失败？**

A: `corecore` 是必选依赖，编译产物（`.pyd` / `.so`）与 Python 版本强绑定。常见原因：Python 版本不是 3.12、架构不匹配、或忘了执行 `maturin develop`。当前实现没有 Python 回退，相关模块会抛 `RuntimeError: corecore Rust 扩展未安装…`。

**Q: 钉钉 / ERP 凭据放哪？**

A: 推荐用 `${ENV_VAR}` 在 YAML 中引用环境变量；切勿把 `app_key` / `app_secret` 写进仓库。`requirements.txt` 中 `app_secret` 类敏感字段都标注了 `# pragma: allowlist secret` 让 codespell 跳过。

---

## 公共 API

下面列出 `from X import Y` 在当前代码下**真实可拿到**的符号。完整的协议 / 字段见各子模块的 README 与源码。

```python
# === app 装配门面 ===
from app import (
    App,                      # 应用容器
    AppLifecycle,             # STOPPED / STARTING / READY / STOPPING
    AppConfig,                # YAML schema 顶层
    HealthConfig,             # 健康监控配置
    LoggingConfig,            # 日志配置
    PillarsConfig,            # pillars 配置
    ResilienceConfig,         # 熔断 + 重试配置
    ConfigLoadError,          # YAML 校验失败的清晰错误
    CommandRaised,            # 命令触发事件
    HandlerFailed,            # handler 抛异常时由 corepkg 发布
    IntentRaised,             # Intent 进入 fan-out 前发布
    MessageDelivered,         # 有 target 的 Intent 送达后发布
    StubSource,               # 测试用 Source
    apply_intents,            # 内部 fan-out（暴露用于 hot-swap 测试）
)

# === corepkg.contracts ===
from corepkg.contracts import (
    Envelope,                 # 统一消息体
    Intent,                   # 意图基类
    Target,                   # 发送目标
    SourceKind,               # 消息来源类型
    SourceRef,                # 来源引用
    MsgKind,                  # 消息种类
    RegexRule, KeywordRule,
    AllRule, AnyRule,
    SourceRule, MsgKindRule, TypeRule,
    send_text,                # 发送文本 Intent
    send_image, send_file,    # 发送图片 / 文件 Intent
    audit_log,                # 审计日志 Intent
    remember,                 # 记忆 Intent
    raise_command,            # 命令触发 Intent
    call_workflow,            # 触发 @workflow
    SemanticTopic,
    TopicRegistry,
    topic_from_type,
    topic_from_event,
    EventAction,
    IntentAction,
    Command, CommandBus,      # 命令总线
    PrologRule, PrologEngine, # Prolog 规则（可选依赖）
)

# === corepkg.runtime ===
from corepkg.runtime import (
    handler,                  # @handler 装饰器
    HandlerSpec,              # handler 规范
    HandlerOutcome,           # handler 返回包装
    HandlerGroup,             # handler 调度器
    EventBus, Subscription,   # 进程内事件总线
    Source, StubSource, StubSink,  # Source 基类与测试桩
    DispatchFn,               # dispatch 回调签名
    HOP_LIMIT,                # 消息递归深度上限
    Sender, apply_intents, SendResult,
    CircuitBreaker, CircuitBreakerConfig, CircuitBreakerRegistry,
    CircuitOpenError, RetryConfig, NotSupportedForErpError,
    with_retry,
    IdempotencyCache, InMemoryIdempotencyCache,
    TraceContext, current_trace_id, set_trace_id, reset_trace_id,
    ReconnectFSM,
    HealthMonitor, HealthMonitorConfig,
    HealthStatus, PeerHealthConfig, PeerHealthStatus,
    PhiAccrualMonitor, create_health_monitor_from_config,
    get_logger,               # 统一日志
    new_envelope_id, new_trace_id,
    # Protocol（type hints 用）
    MessageChannel, EventStream, Storage, Cache, CrawlerClient,
)
# Peer / PeerRegistry / BotInstance / ErpInstance / DingtalkToken
# 通过 corepkg.runtime.peer（适配层懒加载 BotInstance / ErpInstance）

# === corepkg.crosscutting ===
from corepkg.crosscutting import (
    Container,                # 组合根
    PillarContext,            # Pillar 自动注入上下文
    AutoInjectable,           # 可选协议
    TracePillar, GuardPillar, AuditPillar,
    TopicRouterPillar, WorkflowPillar, MatchPillar,
    DispatchPillar, SendPillar,  # 预留 Protocol
    RegexClassifier,
    IntentClassifier,
    PluginManifest, load_plugin, install_plugin,
    TraceStore,
    DispatchTrace,
)

# === corepkg.orchestration ===
from corepkg.orchestration import (
    workflow,                 # @workflow 装饰器
    Step, StepStatus,
    Saga, SagaStatus, SagaCompleted,
    compensation_order,
)

# === corepkg.storage ===
from corepkg.storage import EnvelopeStorageAdapter

# === adapters.crawlers ===
from adapters.crawlers import (
    BaseCrawler,
    BrowserInstance, CrawlerMeta, CrawlerRegistry, IdentityConfig,
    LifecycleManager, MetricsCollector, MetricsConfig,
    PagePool, ProxyConfig, RateLimiter, RateLimitConfig, RetryConfig,
    create_enhanced_crawler,
    CrawlerError, CaptchaError, NetworkError, RateLimitError,
    DispatchCrawler, DispatchSession, ReportConfig, ReportDownloader,
    fetch_daily_touch, fetch_login_skill_ids,
    fetch_queue_status, fetch_touch_records,
)

# === adapters.database ===
from adapters.database import (
    DbClient, DbHook, DbResult, PaginatedResult,
    MySqlClient, PostgreSqlClient,
    DbMetricsCollector, DbMetricsConfig, create_metrics_collector,
    Pagination, paginate,
    build_insert, build_update, build_upsert, sanitize_identifier,
    DbError, DbConnectionError, QueryTimeoutError, QuerySyntaxError,
    ConstraintViolationError, TransactionError, TransactionRollbackError,
    DeadlockError, RateLimitError, DatabaseNotFoundError,
)

# === adapters.messaging ===
from adapters.messaging import (
    BotInstance, DingtalkToken, DingtalkStreamSource,
    ErpInstance, ErpClientSource, ErpServerSource,
)

# === adapters.scheduler ===
from adapters.scheduler import (
    TickSource, TickSpec,
    IntervalSource, IntervalTask, IntervalTriggerSpec,
    CalendarSpec, DailyTriggerSpec, TriggerSpec, TriggerMode,
    SchedulerSource, SchedulerManager,
    SchedulerPersistence, SchedulerState, TriggerRecord,
    SchedulerMetricsCollector, SchedulerMetrics, TriggerMetrics,
)

# === adapters.storage ===
from adapters.storage import (
    MemoryCache, TtlCache, CacheHook, CacheStats, CacheEntry,
    JsonFileStorage, StorageHook,
    SnapshotStore, SnapshotMeta,
)

# === adapters.workflows ===
from adapters.workflows import (
    SagaStore, SagaStoreHook,
    DuckDbSagaStore, MemorySagaStore,
    SagaHistory, SagaRecord, SagaStats, StepRecord,
    SagaNotifier, SagaNotifierGroup, SagaAlertPolicy,
    SagaStoreError, SagaNotFoundError, SagaSerializationError,
)
```

---

## 部署注意事项

### 日志

日志默认写入 `logs/app.log`，建议：

- 生产环境挂载独立日志目录
- 配置日志轮转（默认 10MB/文件，保留 5 个备份）

### Windows 部署

- 用 NSSM 把 [`watchdog/`](watchdog/) 注册为 Windows Service（`watchdog` 再托管 `main.py`）。
- 注意：Windows 不支持 SIGTERM，已做兼容处理。

### Linux 部署

- 用 systemd 管理 `watchdog` 服务（模板：`configs/new-ding-watchdog.service`）。
- watchdog 本身崩溃时，systemd 回收全部子进程（含 Chromium / Playwright）。

### 健康检查

生产环境建议：

- 配合 Kubernetes Liveness/Readiness Probe，命中 `:8081/health/ready`
- 对端 `restart_command` 需确保 SSH 免密登录

---

## License

项目遵循 Apache-2.0 许可证，详见 [LICENSE](LICENSE) 文件。
