# 覆盖缺口报告 (Gap Report)

> 阶段 2A 交付物。行为面 × 十种手段覆盖矩阵与缺口分类。

## 缺口总览

| 层 | 现有测试 | 契约 | 属性 | 仿真 | 突变 | 模糊 | 快照 | 架构 | 性能 | 安全 | 文档 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Rust corecore | 74 | ⚠️ | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | N/A |
| Python corepkg | 489 | ⚠️ | ❌ | ❌ | ⚠️ | ❌ | ❌ | ✅ | ❌ | ✅ | ⚠️ |
| Go watchdog | 17 | N/A | ❌ | ❌ | N/A | ❌ | N/A | ✅ | ❌ | ❌ | N/A |
| adapters | ✅ | N/A | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ |
| app | ✅ | N/A | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ |

**图例**：✅ 已覆盖 | ⚠️ 弱覆盖（有但不够） | ❌ 未覆盖 | N/A 不适用

---

## P0 缺口（数据正确性/FFI 边界/状态机/并发/解析不崩溃）

### P0-01: FFI 契约测试不完整
- **现状**：74 条 Rust 测试 + 2 个 Python FFI 测试文件（test_circuit_breaker_ffi.py, test_rate_limit_ffi.py）
- **缺失**：14 个 FFI 暴露面中仅 2 个有 Python 侧测试（CircuitBreaker, RateLimiter/TokenBucket）。其余 12 个（IdempotencyStore, TtlCache, HandlerMatcher, IntentOrchestrator, DingtalkMessageParser, ErpMessageParser, TraceWriter, encode_intents, encode_send_result, RuleEngine, CircuitBreakerRegistry）无 Python 侧暴露测试
- **参照**：pydantic-core 每个 `#[pymethod]` 至少一条 Python 测试
- **补测**：为每个缺失的 FFI 暴露面创建 `test_*_ffi.py`

### P0-02: 属性测试完全缺失（三语言）
- **现状**：零 Hypothesis/loom 测试
- **缺失**：
  - CircuitBreaker 状态机不变式（CLOSED→OPEN→HALF_OPEN→CLOSED 终态一致性）
  - TokenBucket 补充数学不变式（tokens 永不超 capacity，rate 与消耗匹配）
  - Idempotency claim 单赢家不变式（并发 claim 同一 key 恰好一个成功）
  - TtlCache LRU+TTL 不变量（驱逐后 key 不存在，命中不超过总 set）
  - 事件传播链不变式（dispatch → IntentRaised → MessageDelivered 顺序）
- **参照**：tokio loom 穷举线程交错，Huginn Hypothesis RuleBasedStateMachine
- **补测**：每类核心不变量 ≥1 条 Hypothesis 属性测试

### P0-03: 时间依赖测试使用真实时钟
- **现状**：test_resilience.py 中 2 条测试使用 `asyncio.sleep(0.01)` 等待窗口到期（不可靠）
- **缺失**：所有 7 个可注入时间依赖点均未使用虚拟时钟
- **参照**：tokio `start_paused` + `time::advance`
- **补测**：为 Rust 侧时间依赖点（T001-T005）添加 `#[tokio::test(start_paused = true)]` 测试

### P0-04: 解析入口模糊测试完全缺失
- **现状**：零 fuzz 目标
- **缺失**：10 个解析入口（R001-R010）无 fuzz 覆盖
- **参照**：serde 逐错误变体测试，cargo-fuzz 累积 corpus
- **补测**：为 envelope_builder JSON 解析和 rule_engine regex 编译创建 fuzz 目标

### P0-05: 序列化快照/契约测试缺失
- **现状**：零快照测试
- **缺失**：34 种 Intent 的 `to_builtins` 序列化、Envelope 序列化、DispatchTrace JSON、事件 msgspec.Struct 字段 golden
- **参照**：pydantic-core inline-snapshot 内联快照
- **补测**：为序列化面创建快照测试（inline-snapshot），每个类型至少 1 条

### P0-06: 并发不变量无确定性验证
- **现状**：test_concurrent.py 有 8 条并发测试，但使用真实 asyncio 调度，不保证穷举交错
- **缺失**：Idempotency 并发 claim 单赢家、CircuitBreaker 半开并发准入、RateLimiter 并发 check
- **参照**：tokio loom 穷举所有线程交错
- **补测**：Rust 侧用 loom（或至少 `#[tokio::test]` 并发 spawn）验证并发不变量

---

## P1 缺口（错误路径/边界值/恢复/时间语义）

### P1-01: 错误路径覆盖不足
- **现状**：36 条错误分支，约 10 条有测试覆盖
- **缺失**：ER01-ER06（CircuitBreaker 构造校验）已有 Rust 侧测试，但 ER07-ER15（Idempotency/RateLimiter/TokenBucket/TtlCache 构造校验）仅 Rust 侧有，Python 暴露侧无
- **补测**：为每个错误分支补充 Python 侧异常传播测试

### P1-02: 边界值通则缺失
- **缺失**：空 payload、schema 空串/null/缺字段/extra（forbid 策略）、阈值恰好/差一次、TTL 恰好到期、并发度 0/1/最大、UTF-8 边界、批次单元素
- **补测**：为关键边界值添加 table-driven 测试

### P1-03: Saga 全状态机无覆盖
- **现状**：test_saga.py 和 test_saga_compensation.py 有 2 个文件，但覆盖不完整
- **缺失**：S015-S019 全部 5 个 Saga 状态转移
- **补测**：Saga 完整状态机测试（DONE/FAILED/COMPENSATED/COMPENSATE_FAILED）

### P1-04: 健康检查分层无测试
- **缺失**：依赖故障→ready 红 live 绿、进程内部故障→live 红、恢复后回绿
- **补测**：HTTP 集成测试覆盖 /health/live 和 /health/ready 分层语义

### P1-05: 进程管理平台差异无测试
- **现状**：Go 侧有 probe_test.go 但无 process 测试
- **缺失**：Linux vs Windows 的 SIGTERM→宽限→SIGKILL 序列、孤儿进程清理
- **补测**：真子进程测试（`exec.Command("sleep", "30")`）

---

## P2 缺口（性能/文档/架构扩展/依赖审计深化）

### P2-01: 性能基准无基线对比
- **现状**：pytest-benchmark 已配置但无 `--benchmark-compare` 历史对比机制
- **缺失**：rule_engine AC 自动机、handler_matcher 匹配热路径、collect_intents 延迟、apply_intents 吞吐
- **补测**：创建基准套件 + baseline.json + CI 对比

### P2-02: 突变测试范围过窄
- **现状**：mutmut 仅覆盖 `corepkg/contracts/*`
- **缺失**：matching.py、sender.py、_orchestration.py 等逻辑密集模块未变异
- **补测**：扩展 mutmut 范围 + 引入 cargo-mutants 覆盖 Rust 侧

### P2-03: 文档/API 契约测试缺失
- **缺失**：erp_server FastAPI/WS 端点无 TestClient 集成测试、/health 端点无 OpenAPI golden
- **补测**：TestClient 覆盖所有 HTTP/WS 端点

### P2-04: 安全扫描规则集不完整
- **现状**：pip-audit + detect-secrets 已配置
- **缺失**：semgrep 自定义规则（SQL 拼接、token 硬编码）、cargo-audit、govulncheck
- **补测**：添加 semgrep 自定义规则 + cargo-audit + govulncheck 入 CI

---

## 手段缺失汇总

| 手段 | 缺口类型 | 详情 |
|------|---------|------|
| 属性测试 | **手段缺失** | 三语言零 Hypothesis/loom 测试 |
| 确定性仿真 | **手段缺失** | 零虚拟时钟测试，现有测试依赖真实 sleep |
| 模糊测试 | **手段缺失** | 零 fuzz 目标 |
| 快照测试 | **手段缺失** | 零快照测试 |
| 突变测试 | **范围缺失** | Python 仅 contracts/，Rust 无 cargo-mutants |
| 性能回归 | **纪律缺失** | 基准存在但无基线对比机制 |
| 架构检查 | **范围缺失** | import-linter 已配置但未扩展，cargo-deny 未配置 |
| 安全扫描 | **范围缺失** | semgrep 自定义规则缺失，cargo-audit/govulncheck 未入 CI |
| 文档契约 | **范围缺失** | FastAPI TestClient 未使用，OpenAPI golden 缺失 |

---

## 执行优先级

1. **毒化项**：3 条 `asyncio.sleep(0.01)` 非确定性修复（P0-03）
2. **P0 缺口**：FFI 契约补齐（P0-01）、属性测试（P0-02）、虚拟时钟（P0-03）、fuzz（P0-04）、快照（P0-05）、并发不变量（P0-06）
3. **P1 缺口**：错误路径（P1-01）、边界值（P1-02）、Saga（P1-03）、健康检查（P1-04）、进程管理（P1-05）
4. **P2 缺口**：性能基准（P2-01）、突变扩范围（P2-02）、文档契约（P2-03）、安全规则（P2-04）