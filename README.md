# 统一事件总线 (new_ding v8)

> 钉钉 + ERP + 定时事件 → 统一消息总线 → 一套规则 → 一组 handler → 同时向 bot / ERP 发送回复

## 项目简介

第三方消息（钉钉群机器人、企业 ERP WebSocket、内网定时 tick）统一汇入 **Envelope**，由 `Rule` 引擎匹配注册的 **Handler**，handler 返回 **Intent**（声明式意图），由 **App** 统一 fan-out 到任意 **Peer**（钉钉 bot、企业 ERP）。

**核心架构**：

```
┌─────────────────────────────────────────────────────────────┐
│                        Python 代码                           │
│   corepkg/                  features/           app/        │
│   ├── contracts/           ├── order/          __init__     │
│   ├── runtime/             └── schedule/        _container  │
│   ├── crosscutting/                          config_loader  │
│   ├── orchestration/                          schemas       │
│   └── storage/                                                │
└─────────────────────────────┬───────────────────────────────┘
                              │ imports
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                   Python 适配层                              │
│   corepkg/*_corecore.py    (按需延迟导入 + 回退)             │
└─────────────────────────────┬───────────────────────────────┘
                              │ FFI (PyO3)
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    Rust 核心库 (corecore)                   │
│   corecore/src/                                              │
│   ├── rule_engine.rs      # 预编译正则 + AC 自动机          │
│   ├── idempotency.rs     # parking_lot + DashMap           │
│   ├── rate_limiter.rs    # 滑动窗口限流器                   │
│   ├── token_bucket.rs    # 令牌桶限流器                     │
│   ├── circuit_breaker.rs  # 基于 tokio 的异步状态机           │
│   ├── envelope.rs         # serde_json 序列化                │
│   └── flatbuffers_serde.rs # FlatBuffers 可选序列化          │
└─────────────────────────────────────────────────────────────┘
```

**核心特性**：

- **统一消息模型**（Envelope / msgspec.Struct，frozen + kw_only）
- **声明式 Intent 体系**（send_text / send_image / send_file / audit_log / raise_command）
- **可插拔横切关注点**（Pillar：trace、guard、topic、workflow、classifier）
- **Saga 流程编排**（多步事务 + 失败补偿）
- **CommandBus 命令总线**（跨组件命令式触发）
- **Rust 高性能扩展**（RuleEngine、IdempotencyStore、RateLimiter、CircuitBreaker）
- **双序列化后端**（JSON / FlatBuffers，可配置）
- **Phi Accrual 健康监控**

---



## 快速开始



### 1. 环境要求

- **Python**: 3.12
- **Rust**: stable（用于编译 corecore 扩展）
- **操作系统**: Windows / Linux / macOS
- **推荐**: 使用虚拟环境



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

# 构建 Rust 扩展（可选，但推荐）
cd corecore
maturin develop --release
cd ..
```



### 3. 配置

```bash
# 复制配置模板
copy configs\app.yaml.example configs\app.yaml   # Windows
# cp configs/app.yaml.example configs/app.yaml   # Linux/macOS
```

编辑 `configs/app.yaml`，配置说明：

```yaml
app:
  # 消息发送目标（必须）
  peers:
    - kind: bot
      name: default
      app_key: ${DINGTALK_APP_KEY}      # 推荐使用环境变量
      app_secret: ${DINGTALK_APP_SECRET}
      robot_code: ${DINGTALK_ROBOT_CODE}
      conversation_windows:
        default: ${DINGTALK_CONVERSATION_ID}

  # 消息来源（必须）
  sources:
    - kind: dingtalk
      name: default
      app_key: ${DINGTALK_APP_KEY}
      app_secret: ${DINGTALK_APP_SECRET}

  # 启用的 handler 模块
  handlers:
    - features.order.handlers.query
    - features.order.handlers.help
    - features.schedule.handlers.oncall
```

> **环境变量配置**（推荐）：在生产环境使用 `${ENV_VAR}` 语法读取环境变量，而不是明文配置。



### 4. 启动

```bash
python main.py --config configs/app.yaml
```



### 5. 测试与质量检查

> **提示**：脚本会自动从 `tools/` 解析仓库根，并使用 `.venv\Scripts\python.exe`，
> 因此可以在任意当前目录下调用。`.cache/` 下的生成物均被 Git 忽略。

Windows PowerShell 下使用 `tools/` 中的统一入口：

```powershell
# 测试入口（仅运行 pytest，不收集覆盖率）
.\tools\testing\test.ps1                                # 运行全套测试（默认排除 benchmark）
.\tools\testing\test.ps1 -Path tests\unit\corepkg       # 仅运行指定测试目录
.\tools\testing\test.ps1 -k handler -m "not benchmark"   # 按关键字 + 标记过滤
.\tools\testing\test.ps1 -x -q                          # 失败即停 + 简洁输出

# 覆盖率入口（启用 pytest-cov，HTML 写入 .cache\coverage\html）
.\tools\testing\coverage.ps1                            # 全量测试并生成覆盖率报告
.\tools\testing\coverage.ps1 -Path tests\contract        # 仅对契约测试做覆盖率

# 统一质量门禁（静态分析 + 测试 + 安全 + 可选变异测试 + Go watchdog）
.\tools\quality\check.ps1                               # 默认运行所有质量检查
.\tools\quality\check.ps1 -SkipAudit                    # 跳过 pip_audit 漏洞审计
.\tools\quality\check.ps1 -SkipMutation                 # 跳过 mutmut 变异测试
.\tools\quality\check.ps1 -SkipHeavy                    # 跳过变异测试和 typeguard
```

各脚本的细节、参数语义与缓存位置请参阅：

- `tests/README.md` — 测试组织、标记、契约与并发约定。
- `tools/testing/README.md` — `test.ps1` / `coverage.ps1` 的全部参数和行为。
- `tools/quality/check.ps1` 顶部注释 — 质量门禁的退出码与开关选项说明。

---



## 核心概念



### 1. Envelope - 统一消息体

所有进入系统的消息都会被包装成 Envelope：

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



### 2. Handler - 消息处理函数

Handler 是核心业务逻辑单元：

```python
from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler


@handler(
    rules=[RegexRule(r"^/订单\s+(\S+)")],
    send_to=[Target(kind="bot", name="default")],
    priority=10,
)
async def order_query(env, send, *, order_usecase):
    order_id = env.match.group(1)
    result = await order_usecase.query(order_id, env.sender_name or "同学")
    return [send_text(result.content)]
```

**Handler 签名要求**：

- 必须是 `async def`
- 前两个参数必须是 `env` 和 `send`（位置参数）
- 依赖注入通过 `kw-only` 参数（`*` 之后）



### 3. Intent - 声明式意图

Handler 返回 Intent 声明"想做什么"，实际发送由 App 统一处理：

```python
from corepkg.contracts.intent import send_text, send_image, audit_log, raise_command

# 发送文本
send_text("hello", target=Target(kind="bot", name="default"))

# 发送图片
send_image("https://example.com/image.png")

# 审计日志
audit_log("order.queried", order_id="12345")
```



### 4. App - 应用容器

App 是整个系统的入口点，负责协调所有组件：

```python
from app import App

app = App()
app.register_source(your_source)
app.register_peer(your_peer)
app.register_handler(order_query)
app.register_dep(order_usecase=OrderUseCase(InMemoryOrderRepository()))

await app.run()  # 阻塞直到 SIGINT/SIGTERM
```

或从 YAML 加载：

```python
app = App.from_yaml("configs/app.yaml")
```

---



## 项目结构

```
new_ding/
├── corepkg/                    # 底层平台抽象（无 SDK 依赖）
│   ├── contracts/              #   数据结构（Envelope, Intent, Rule, SemanticTopic）
│   ├── runtime/                #   运行时（EventBus, Handler, Matching, Sender）
│   ├── crosscutting/          #   横切关注点（Pillar, Router, Plugin）
│   ├── orchestration/         #   Saga 流程编排
│   ├── storage/               #   存储适配层（EnvelopeStorageAdapter）
│   └── serialization.py       #   序列化抽象（JSON / FlatBuffers）
├── corecore/                   # Rust 高性能扩展
│   ├── src/                   #   Rust 源码
│   │   ├── lib.rs             #     PyO3 模块入口
│   │   ├── rule_engine.rs     #     规则匹配引擎（LRU + AC 自动机）
│   │   ├── idempotency.rs     #     幂等存储
│   │   ├── rate_limiter.rs    #     滑动窗口限流器
│   │   ├── token_bucket.rs    #     令牌桶限流器
│   │   ├── circuit_breaker.rs  #     异步熔断器
│   │   ├── envelope.rs        #     信封序列化
│   │   └── flatbuffers_serde.rs #   FlatBuffers 可选序列化
│   └── benchmarks/            #   性能基准测试
├── adapters/                   # 具体实现适配器
│   ├── messaging/             #   消息收发（钉钉/ERP/Tick）
│   ├── scheduler/             #   定时任务
│   ├── storage/               #   存储实现
│   ├── database/              #   数据库实现
│   └── workflows/              #   Saga 持久化
├── app/                        # 应用容器
│   ├── __init__.py            #   App 主容器
│   ├── _container.py          #   容器实现
│   ├── config_loader.py        #   YAML 装配
│   └── schemas.py             #   Pydantic 配置 schema
├── features/                   # 业务能力
│   ├── order/                 #   订单功能
│   └── schedule/              #   排班功能
├── configs/
│   └── app.yaml.example       #  配置模板
├── tests/                      # 测试代码
├── tools/                      # 开发工具、质量配置和测试入口
│   ├── quality/               #   静态分析配置与统一检查脚本
│   └── testing/               #   测试与覆盖率脚本
├── pytest.ini                  # Pytest 与 IDE 测试发现配置
└── main.py                     # 入口
```



### 目录职责


| 目录                       | 职责            | 稳定性 |
| ------------------------ | ------------- | --- |
| `corepkg/contracts/`     | 纯数据结构，无副作用    | ★★★ |
| `corepkg/runtime/`       | 运行时抽象，不依赖 SDK | ★★★ |
| `corepkg/crosscutting/`  | 横切关注点         | ★★☆ |
| `corepkg/orchestration/` | Saga 流程编排     | ★★☆ |
| `corepkg/storage/`       | 存储适配层         | ★★☆ |
| `corecore/src/`          | Rust 高性能扩展    | ★★☆ |
| `adapters/`              | 具体协议实现        | ★★☆ |
| `features/`              | 业务代码          | ★☆☆ |
| `app/`                   | 装配入口          | ★★☆ |
| `tests/`                 | 单元测试与集成测试     | -   |
| `tools/`                 | 质量检查配置和测试执行入口 | -   |


---



## Pillar 横切关注点


| Pillar       | 用途        | 默认                           |
| ------------ | --------- | ---------------------------- |
| `trace`      | 全链路追踪     | TraceStore / OTelTracePillar |
| `guard`      | 限流/鉴权     | SlidingWindowRateLimiter     |
| `topic`      | 语义路由预筛    | TopicRouterPillar            |
| `workflow`   | Saga 流程入口 | None                         |
| `classifier` | LLM 意图分类  | RegexClassifier              |


---



## 序列化层

支持两种序列化格式，可通过 YAML 配置切换：

```yaml
pillars:
  serialization:
    storage_format: "json"      # 或 "flatbuffers"
    log_format: false
```


| 格式          | 说明               | 性能  | 依赖                             |
| ----------- | ---------------- | --- | ------------------------------ |
| JSON        | msgspec JSON（默认） | 中等  | 无                              |
| FlatBuffers | 二进制序列化           | 高   | corecore + flatbuffers feature |


启用 FlatBuffers：

```bash
cd corecore
cargo build --features flatbuffers
maturin develop --features flatbuffers
```

---



## 质量检查与测试工具

> **目录约定**：`tools/` 下按职责拆分为 `quality/`（静态分析 + 架构门禁 + 安全审计）
> 与 `testing/`（pytest + pytest-cov）。脚本以 `$PSScriptRoot` 为基准解析项目根，
> 因此既可从仓库根调用，也可从任意子目录调用。

开发工具统一放在 `tools/` 下，脚本会自动定位项目根目录并使用 `.venv`，可从项目内任意位置调用。

### 静态分析

```powershell
.\tools\quality\check.ps1
```

该入口统一运行 Ruff 全量静态规则、Pyrefly strict 类型门禁、架构与依赖检查、动态测试质量、安全审计和文档拼写检查。门禁固定 Python 3.12，要求 branch coverage 不低于 70.0%；Pyrefly 是唯一类型硬门禁。
脚本内嵌了 `-SkipAudit` / `-SkipMutation` / `-SkipHeavy` 三个开关，
分别在 CI 离线或本地快速反馈时使用；退出码 0 = 全部通过，1 = 至少一项失败，2 = 环境前置条件不满足。

### 测试与覆盖率

```powershell
.\tools\testing\test.ps1
.\tools\testing\test.ps1 -Path tests\unit\features -q
.\tools\testing\coverage.ps1
```

Pytest 缓存写入 `.cache/pytest/`，覆盖率数据与 HTML 报告写入 `.cache/coverage/`。
这些生成物均由 Git 忽略。`test.ps1` 只调用 pytest；`coverage.ps1` 在此基础上追加
`--cov-*` 选项，并显式设置 `COVERAGE_FILE`，与 `tools/quality/.coveragerc` 中的
`fail_under = 70.0` 保持一致。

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
    name="order_notify",  # 唯一名称
    rules=[RegexRule(r"^/通知\s+(\S+)")],  # 匹配规则
    send_to=[Target(kind="bot", name="default")],
    priority=10,  # 越小越先执行
)
async def order_notify(env, send, *, order_usecase):
    # env.match 包含正则匹配结果
    order_id = env.match.group(1)
    result = await order_usecase.notify(order_id)
    return [send_text(result.content)]
```

1. 在配置文件中注册：

```yaml
handlers:
  - features.order.handlers.query
  - features.order.handlers.notify   # 新增
```



### 依赖注入

Handler 声明依赖后，在 App 中注册：

```python
# 方式 1: 直接值
app.register_dep(order_usecase=OrderUseCase(repo))

# 方式 2: 工厂函数
app.register_dep(order_usecase=make_order_usecase())
```

在 YAML 中配置工厂函数：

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

---



## 健康监控

基于 **Phi Accrual 故障检测**，监控对端节点健康状态。

### φ 值含义


| φ 值       | 含义                    |
| --------- | --------------------- |
| φ < 4     | 正常                    |
| 4 ≤ φ < 8 | 可疑                    |
| φ ≥ 8     | **确认死亡**（99.9999% 置信） |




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


| 端点                  | 说明        |
| ------------------- | --------- |
| `GET /health`       | 进程存活      |
| `GET /health/live`  | 存活检查      |
| `GET /health/ready` | 就绪检查（可扩展） |


---



## Rust 扩展 (corecore)

corecore 以 Rust 实现了 corepkg 中若干性能关键模块：


| 模块                       | 说明                         | 性能             |
| ------------------------ | -------------------------- | -------------- |
| RuleEngine               | LRU 缓存 + Aho-Corasick 自动机  | ~250,000 ops/s |
| IdempotencyStore         | parking_lot + DashMap 线程安全 | ~3,000 ops/s   |
| SlidingWindowRateLimiter | 滑动窗口限流                     | ~3,300 ops/s   |
| TokenBucketRateLimiter   | 令牌桶限流                      | O(1) check     |
| CircuitBreaker           | tokio 异步状态机                | -              |
| Envelope 序列化             | serde_json / FlatBuffers   | ~300,000 ops/s |




### 构建

```bash
cd corecore

# 开发构建（快速）
maturin develop

# 发布构建（启用全部优化）
maturin develop --release

# 构建可分发的 wheel 包
maturin build --release

# 启用 FlatBuffers
cargo build --features flatbuffers
maturin develop --features flatbuffers
```



### Fallback 保护机制

即使没有 Rust 扩展，应用仍能正常运行（降级到纯 Python 实现）：

```python
from corepkg.runtime.idempotency_corecore import RUST_AVAILABLE

print(f"正在使用 Rust 后端: {RUST_AVAILABLE}")
```

---



## 常见问题

**Q: 为什么用 msgspec.Struct 而不是 dataclass？**

A: msgspec 比 dataclasses 快约 5-10x，且原生支持 frozen、kw_only。

**Q: Handler 应该用** `await send.text()` **还是** `return [send_text(...)]`**？**

A: 两种都支持。Intent 风格更声明式，便于审计；旧风格写起来更顺。新 handler 建议 Intent 风格。

**Q: EventBus 和 Kafka/RabbitMQ 什么关系？**

A: EventBus 是**进程内**总线，跨进程请用消息队列。

**Q: Saga 何时启用？**

A: 当业务出现"多步原子事务 + 失败补偿"需求时，把 handler 改成 `@handler(is_workflow=True, workflow_name="...")` 即可。

**Q: 健康监控不生效？**

A: 检查两处配置：

1. YAML 中 `health_monitor.enabled: true`
2. 代码中 `App()` 时 `use_health_monitor=True`（默认 False）

**Q: FlatBuffers 序列化如何启用？**

A: 需要在 corecore 目录执行 `cargo build --features flatbuffers` 和 `maturin develop --features flatbuffers`，然后在 YAML 中配置 `pillars.serialization.storage_format: "flatbuffers"`。

---



## 公共 API

```python
# === app 包 ===
from app import (
    App,                    # 主容器
    AppLifecycle,           # 生命周期状态枚举
    ConfigLoadError,        # YAML 校验失败的清晰错误
    StubSource,             # 测试用 Source
    apply_intents,          # 内部 fan-out 实现
)

# === corepkg.contracts 包 ===
from corepkg.contracts import (
    Envelope,               # 统一消息体
    Intent,                 # 意图基类
    Target,                 # 发送目标
    SourceKind,             # 消息来源类型
    MsgKind,                # 消息种类
    RegexRule,              # 正则匹配规则
    KeywordRule,            # 关键词匹配规则
    AllRule,                # AND 组合规则
    send_text,              # 发送文本意图
    send_image,             # 发送图片意图
    send_file,              # 发送文件意图
    audit_log,              # 审计日志意图
    remember,               # 记忆意图
    raise_command,          # 命令触发意图
    SemanticTopic,          # 语义话题
    CommandBus,             # 命令总线
)

# === corepkg.runtime 包 ===
from corepkg.runtime import (
    handler,                # @handler 装饰器
    HandlerSpec,           # handler 规范
    HandlerGroup,          # handler 调度器
    EventBus,              # 进程内事件总线
    Peer,                  # 消息发送对端基类
    PeerRegistry,          # peer 注册表
    HealthMonitor,         # 健康监控
    HealthMonitorConfig,    # 健康监控配置
    Source,                 # 消息源基类
    StubSink,              # 测试用 Sink
    HOP_LIMIT,             # 消息递归深度上限
)

# === corepkg.crosscutting 包 ===
from corepkg.crosscutting import (
    Container,              # 组合根
    GuardPillar,           # 鉴权/限流
    TracePillar,           # 全链路追踪
    TopicRouterPillar,     # 语义路由
    WorkflowPillar,        # Saga 流程入口
    RegexClassifier,       # 正则意图分类器
)

# === corepkg.serialization 包 ===
from corepkg.serialization import (
    EnvelopeSerializer,     # 序列化器
    SerializationFormat,    # 序列化格式枚举
)

# === adapters.workflows 包 ===
from adapters.workflows import (
    SagaStore,             # Saga 持久化协议
    MemorySagaStore,       # 内存实现（测试用）
    DuckDbSagaStore,       # DuckDB 实现（生产用）
)
```

---



## 部署注意事项



### 日志

日志默认写入 `logs/app.log`，建议：

- 生产环境挂载独立日志目录
- 配置日志轮转（默认 10MB/文件，保留 5 个备份）



### Windows 部署

- 使用 NSSM 或 Windows Service Wrapper 包装成服务
- 注意：Windows 不支持 SIGTERM，已做兼容处理



### 健康检查

生产环境建议：

- 配合 Kubernetes Liveness/Readiness Probe
- 对端 `restart_command` 需确保 SSH 免密登录

---



## License

项目遵循 Apache-2.0 许可证，详见 [LICENSE](LICENSE) 文件。