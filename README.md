# 统一事件总线 (new_ding v8)

> 钉钉 + ERP + 定时事件 → 统一消息总线 → 一套规则 → 一组 handler → 同时向 bot / ERP 发送回复

## 项目简介

第三方消息（钉钉群机器人、企业 ERP WebSocket、内网定时 tick）统一汇入 **Envelope**，由 `Rule` 引擎匹配注册的 **Handler**，handler 返回 **Intent**（声明式意图），由 **App** 统一 fan-out 到任意 **Peer**（钉钉 bot、企业 ERP）。

**核心特性**：
- 统一消息模型（Envelope / msgspec.Struct）
- 声明式 Intent 体系（send_text / send_image / audit_log / raise_command）
- 可插拔横切关注点（Pillar：限流、追踪、鉴权、语义路由）
- Saga 流程编排（多步事务 + 失败补偿）
- CommandBus 命令总线（跨组件命令式触发）
- 健康监控（Phi Accrual 故障检测）

---

## 快速开始

### 1. 环境要求

- **Python**: 3.12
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
  handler_modules:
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

Windows PowerShell 下使用 `tools/` 中的统一入口：

```powershell
.\tools\testing\test.ps1                              # 运行全套测试
.\tools\testing\test.ps1 -Path tests\unit\core       # 运行指定测试目录
.\tools\testing\coverage.ps1                          # 测试并生成覆盖率报告
.\tools\quality\check.ps1                             # 运行全部静态分析
```

测试代码仍位于 `tests/`，根目录 `pytest.ini` 用于 Pytest 和 IDE 自动发现。脚本、质量工具配置及缓存位置详见 [`tools/README.md`](tools/README.md)。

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
app.register_source(DingtalkStreamSource(name="ops_bot", app_key=..., app_secret=...))
app.register_peer(BotInstance(name="default", app_key=..., ...))
app.register_handler(order_query)
app.register_dep(order_usecase=OrderUseCase(InMemoryOrderRepository()))

await app.start()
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
│   ├── crosscutting/           #   横切关注点（Pillar, Router, Plugin）
│   └── orchestration/          #   Saga 流程编排
├── adapters/                   # 具体实现适配器
│   ├── messaging/              #   消息收发（钉钉/ERP/Tick）
│   ├── persistence/            #   存储/缓存/爬虫
│   └── workflows/              #   Saga 持久化
├── app/                        # 应用容器
│   ├── __init__.py             #   App 主容器
│   ├── config_loader.py        #   YAML 装配
│   ├── schemas.py              #   Pydantic 配置 schema
│   └── factories.py            #   依赖工厂函数
├── features/                   # 业务能力
│   ├── order/                  #   订单功能
│   └── schedule/               #   排班功能
├── configs/
│   └── app.yaml.example        #  配置模板
├── tests/                      # 测试代码
├── tools/                      # 开发工具、质量配置和测试入口
│   ├── quality/                #   静态分析配置与统一检查脚本
│   └── testing/                #   测试与覆盖率脚本
├── pytest.ini                  # Pytest 与 IDE 测试发现配置
└── main.py                     # 入口
```

### 目录职责

| 目录 | 职责 | 稳定性 |
| --- | --- | --- |
| `corepkg/contracts/` | 纯数据结构，无副作用 | ★★★ |
| `corepkg/runtime/` | 运行时抽象，不依赖 SDK | ★★★ |
| `corepkg/crosscutting/` | 横切关注点 | ★★☆ |
| `corepkg/orchestration/` | Saga 流程编排 | ★★☆ |
| `adapters/` | 具体协议实现 | ★★☆ |
| `features/` | 业务代码 | ★☆☆ |
| `app/` | 装配入口 | ★★☆ |
| `tests/` | 单元测试与集成测试 | - |
| `tools/` | 质量检查配置和测试执行入口 | - |

---

## 质量检查与测试工具

开发工具统一放在 `tools/` 下，脚本会自动定位项目根目录并使用 `.venv`，可从项目内任意位置调用。

### 静态分析

```powershell
.\tools\quality\check.ps1
```

该入口统一运行 Ruff 全量静态规则、Pyrefly strict 类型门禁、架构与依赖检查、动态测试质量、安全审计和文档拼写检查。门禁固定 Python 3.12，要求 branch coverage 不低于当前 79.8% 精确基线；Pyrefly 是唯一类型硬门禁，Pydoclint 只补充 Ruff D 规则无法覆盖的签名一致性。CVE 审计可能访问网络，mutmut 需要 WSL 中的 Python 3.12。离线或本地快速检查可使用：

```powershell
.\tools\quality\check.ps1 -SkipAudit -SkipMutation -SkipHeavy
```

Ruff `ALL`、Pyrefly strict、Typeguard、Hypothesis、pytest-randomly、mutmut、Import Linter、Deptry、pip-audit、detect-secrets 和 Codespell/Pydoclint 均属于质量链；Pyrefly 是唯一类型硬门禁。

### 测试与覆盖率

```powershell
.\tools\testing\test.ps1
.\tools\testing\test.ps1 -Path tests\unit\features -q
.\tools\testing\coverage.ps1
```

Pytest 缓存写入 `.cache/pytest/`，覆盖率数据与 HTML 报告写入 `.cache/coverage/`。这些生成物均由 Git 忽略。工具清单、参数和配置约定见 [`tools/README.md`](tools/README.md)。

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

2. 在配置文件中注册：

```yaml
handler_modules:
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

## 业务 Handler 总览

| Handler | 关键字 | 行为 |
| --- | --- | --- |
| `order_query` | `/订单 <id>` | 查询订单状态 |
| `order_help` | `/订单` | 显示帮助 |
| `order_issue` | `/上报 ...` | 提交问题工单 |
| `urgent` | `/紧急 <描述>` | 紧急工单转发 |
| `oncall` | `/值班` | 值班查询 |
| `swap` | `/换班 <老> <新>` | 调换值班 |

---

## Pillar 横切关注点

| Pillar | 用途 | 默认 |
| --- | --- | --- |
| `trace` | 全链路追踪 | TraceStore |
| `guard` | 限流/鉴权 | SlidingWindowRateLimiter |
| `topic` | 语义路由预筛 | TopicRouterPillar |
| `workflow` | Saga 流程入口 | None |
| `classifier` | LLM 意图分类 | RegexClassifier |

---

## 健康监控

基于 **Phi Accrual 故障检测**，监控对端节点健康状态。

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
      host: "192.168.1.101"
      health_port: 8080
      restart_command: "ssh user@192.168.1.101 'systemctl restart erp-service'"
```

### 健康检查端点

| 端点 | 说明 |
| --- | --- |
| `GET /health` | 进程存活 |
| `GET /health/live` | 存活检查 |
| `GET /health/ready` | 就绪检查（可扩展） |

---

## 常见问题

**Q: 为什么用 msgspec.Struct 而不是 dataclass？**

A: msgspec 比 dataclasses 快约 5-10x，且原生支持 frozen、kw_only。

**Q: Handler 应该用 `await send.text()` 还是 `return [send_text(...)]`？**

A: 两种都支持。Intent 风格更声明式，便于审计；旧风格写起来更顺。新 handler 建议 Intent 风格。

**Q: EventBus 和 Kafka/RabbitMQ 什么关系？**

A: EventBus 是**进程内**总线，跨进程请用消息队列。

**Q: Saga 何时启用？**

A: 当业务出现"多步原子事务 + 失败补偿"需求时，把 handler 改成 `@handler(is_workflow=True, workflow_name="...")` 即可。

**Q: 健康监控不生效？**

A: 检查两处配置：
1. YAML 中 `health_monitor.enabled: true`
2. 代码中 `App()` 时 `use_health_monitor=True`（默认 False）

---

## 公共 API

```python
from app import (
    App,  # 主容器
    StubSource,
    StubSink,  # 测试用
    Target,  # 发送目标
    EventBus,  # 进程内事件总线
    IntentRaised,  # Intent 派发事件
    MessageDelivered,  # 消息送达事件
    HandlerFailed,  # handler 异常事件
    CommandRaised,  # 命令触发事件
    PeerDied,  # 对端死亡事件
    send_text,
    send_image,
    send_file,  # Intent 工厂
    audit_log,
    remember,
    raise_command,
)

from corepkg.runtime import (
    handler,
    HandlerSpec,
    EventBus,
    Peer,
    PeerRegistry,
    HealthMonitor,
    HealthMonitorConfig,
)

from corepkg.contracts import (
    Envelope,
    SourceKind,
    MsgKind,
    Intent,
    SemanticTopic,
    RegexRule,
    KeywordRule,
    AllRule,
    Command,
    CommandBus,
)

from corepkg.crosscutting import (
    Container,
    GuardPillar,
    TracePillar,
    TopicRouterPillar,
    WorkflowPillar,
    PluginManifest,
    RegexClassifier,
)

from adapters.workflows import (
    SagaStore,
    MemorySagaStore,
    SqliteSagaStore,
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


## License

内部项目，暂未公开授权。
