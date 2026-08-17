# 统一事件总线 (new_ding)

> 钉钉 + ERP + 定时事件 → 统一消息总线 → 一套规则 → 一组 handler → 同时向 bot / ERP 发送回复

## 项目简介

第三方消息（钉钉群机器人、企业 ERP WebSocket、内网定时 tick）统一汇入 **Envelope**，由 `Rule` 引擎匹配注册的 **Handler**，handler 返回 **Intent**（声明式意图），由 **App** 统一 fan-out 到任意 **Peer**（钉钉 bot、企业 ERP）。

整个仓库由四层组成：

- **Platform（`corepkg/`）** — 纯数据结构 + 运行时抽象，无 SDK 依赖。
- **Adapters（`adapters/`）** — `corepkg` 定义的所有 Protocol 的真实实现。
- **App（`app/`）** — 装配入口：把 sources、peers、handlers、deps、pillars 装在一起并驱动 dispatch。
- **Features（`features/`）** — 业务代码（订单 / 排班 …），只依赖 Platform + Adapters + App。

**依赖约束**：corepkg → 不依赖 adapters/app/features；adapters → 不依赖 features；features → 不依赖 app 内部实现。

## 核心特性

- **统一消息模型**（`Envelope` / `msgspec.Struct`，frozen + kw_only）
- **声明式 Intent 体系**（`send_text` / `send_image` / `send_file` / `send_card` / `send_ding` / `audit_log` / `remember` / `raise_command` / `query_read_status`）
- **可插拔横切关注点**（Pillar：`trace` / `guard` / `audit` / `topic` / `workflow`）
- **Saga 流程编排**（多步事务 + 失败补偿，存于 DuckDB）
- **Rust 高性能扩展**（`corecore`：RuleEngine、IdempotencyStore、RateLimiter、CircuitBreaker、HandlerMatcher、IntentOrchestrator）
- **Phi Accrual 健康监控** + Go `watchdog` 两级守护

## 快速开始

### 环境要求

- **Python**: 3.12
- **Rust**: stable（必选，用于编译 `corecore` 扩展）
- **Go**: stable（用于编译 `watchdog`，可选）

### 安装

```bash
git clone <repo-url>
cd new_ding
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux/macOS
source .venv/bin/activate

pip install -r requirements.txt
pip install -r requirements-dev.txt

# 构建 Rust 扩展（必选）
cd corecore && maturin develop --release && cd ..

# 构建 watchdog（可选）
cd watchdog && go build -o watchdog.exe . && cd ..
```

### 配置

```bash
copy configs\app.yaml.example configs\app.yaml
```

### 启动

```bash
python main.py --config configs/app.yaml
```

## 项目结构

```
new_ding/
├── corepkg/              # Platform — 纯数据结构 + 运行时抽象
│   ├── contracts/        #   Envelope / Rule / Intent / SemanticTopic / Command
│   ├── runtime/          #   EventBus / Handler / Matching / Sender / Source / Peer
│   ├── crosscutting/     #   Container + Pillar Protocol + Plugin
│   │   └── pillars/      #   rate_limit / token_bucket / otel_trace / topic_router
│   ├── orchestration/    #   Workflow + Saga + Step
│   └── _accel/           #   加速层单例
│
├── corecore/             # 必选 Rust 扩展
│   └── src/              #   PyO3 模块入口
│       ├── rule_engine.rs       # AC 自动机 + LRU
│       ├── handler_matcher.rs   # handler 匹配
│       ├── idempotency.rs       # parking_lot + DashMap
│       ├── rate_limiter.rs      # 滑动窗口
│       ├── token_bucket.rs      # 令牌桶
│       ├── circuit_breaker.rs   # tokio 异步状态机
│       ├── envelope_builder.rs  # Envelope 构建器
│       ├── intent_orchestrator.rs # Intent 编排
│       ├── trace_serde.rs       # Trace 序列化
│       ├── ttl_cache.rs         # LRU + TTL
│       └── utils/               # LRU + 时钟
│
├── adapters/             # Adapters — 协议实现层
│   ├── crawlers/         #   Playwright 爬虫
│   │   └── base/         #   BaseCrawler / BrowserInstance / PagePool / LifecycleManager
│   ├── database/         #   MySQL / PostgreSQL 客户端
│   ├── messaging/        #   钉钉 Bot / Stream / ERP WebSocket
│   ├── scheduler/        #   Tick / Interval + 持久化 + 指标
│   ├── storage/          #   MemoryCache / TtlCache / JsonFileStorage / SnapshotStore
│   ├── workflows/        #   SagaStore + SagaHistory + SagaNotifier
│   └── audit/            #   审计日志文件落盘
│
├── app/                  # App — 装配入口
│   ├── _container.py     #   App 容器实现
│   ├── _msgspec_serializer.py # 序列化辅助
│   ├── config_loader.py  #   YAML 配置加载
│   ├── errors.py         #   公开错误类型
│   ├── factories.py      #   依赖工厂函数
│   └── schemas.py        #   Pydantic schema 校验
├── features/             # Features — 业务代码
│   ├── order/            #   订单（query / submit / issue / help）
│   ├── schedule/         #   排班（oncall / urgent / swap）
│   ├── shared.py         #   共享工具
│   └── semantic.py       #   业务语义定义
├── monitoring/         # Streamlit 实时监控面板
├── watchdog/           # Go 进程看门狗
├── tests/              # 测试
└── tools/              # 测试与质量工具
```

## 质量检查

```powershell
# 测试
.\tools\testing\test.ps1
.\tools\testing\coverage.ps1

# 统一质量门禁
.\tools\quality\check.ps1
```

## 子模块文档

- [`corepkg/README.md`](corepkg/README.md) — Platform 总览
- [`corecore/README.md`](corecore/README.md) — Rust 扩展
- [`adapters/README.md`](adapters/README.md) — Adapters 总览
- [`app/README.md`](app/README.md) — 装配入口
- [`features/README.md`](features/README.md) — 业务代码
- [`monitoring/README.md`](monitoring/README.md) — Streamlit 面板
- [`watchdog/README.md`](watchdog/README.md) — Go 看门狗
- [`tools/README.md`](tools/README.md) — 测试与质量工具
- [`tests/README.md`](tests/README.md) — 测试组织
