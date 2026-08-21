# 统一执行计划 (Execution Plan)

> 阶段 2C 交付物。合并 gap-report.md、test-audit.md、config-audit.md，形成可执行批次计划。

## 执行优先级

### 批次 0：毒化项清理（3 条）

非确定性测试修复。不修复则后续所有时间相关测试不可靠。

| 编号 | 文件 | 测试 | 问题 | 修复 |
|------|------|------|------|------|
| TOX01 | test_resilience.py | test_half_open_to_closed_after_successes | `asyncio.sleep(0.01)` | 改用 Python 虚拟时钟注入 |
| TOX02 | test_resilience.py | test_success_threshold_one | `asyncio.sleep(0.01)` | 同上 |
| TOX03 | test_event_bus.py | (sleep 相关) | `asyncio.sleep(0.01)` | 同上 |

### 批次 1：净室（删除 14 条 + 合并 20 条）

| 编号 | 行动 | 测试 | 理由 |
|------|------|------|------|
| DEL01-06 | 删除 | test_circuit_breaker_boundary.py 中 6 条 | 测 getter/setter/常量/类型继承 |
| DEL07-08 | 删除 | test_resilience.py 中 2 条 | 测 getter/语法糖 |
| DEL09-14 | 删除 | test_intent.py 中 6 条 | 测常量 |
| MRG01 | 合并 | test_idempotency.py + test_idempotency_fence.py 重复项 | 约 10 条重复 |
| MRG02 | 合并 | test_concurrent.py 中与 test_idempotency.py 重复项 | 约 5 条 |
| MRG03 | 合并 | test_dark_scenarios.py 中与 test_rule.py 重复项 | 约 5 条 |

### 批次 2：P0 缺口 — 新建测试

#### 2.1 FFI 契约补齐（12 个缺失暴露面）

| 编号 | 模块 | 文件 | 新测试 |
|------|------|------|--------|
| F01 | IdempotencyStore | tests/unit/corepkg/runtime/test_idempotency_ffi.py | 构造校验 + claim/complete/release 返回值契约 |
| F02 | TtlCache | tests/unit/corepkg/runtime/test_ttl_cache_ffi.py | 构造校验 + get/set/delete 返回值契约 |
| F03 | HandlerMatcher | tests/unit/corepkg/runtime/test_handler_matcher_ffi.py | compile_spec + match_envelope |
| F04 | IntentOrchestrator | tests/unit/corepkg/runtime/test_orchestrator_ffi.py | plan 分组语义 |
| F05 | DingtalkMessageParser | tests/unit/corepkg/runtime/test_envelope_builder_ffi.py | parse_dict 字段提取 |
| F06 | ErpMessageParser | 同上 | parse 字段提取 |
| F07 | TraceWriter | 同上 | write + flush 契约 |
| F08 | encode_intents | 同上 | 序列化 roundtrip |
| F09 | encode_send_result | 同上 | 序列化 roundtrip |
| F10 | RuleEngine | tests/unit/corepkg/runtime/test_rule_engine_ffi.py | match_batch 返回值 |
| F11 | CircuitBreakerRegistry | 合并到已有 test_circuit_breaker_ffi.py | get_or_create/remove/len |
| F12 | TokenBucket | 合并到已有 test_rate_limit_ffi.py | check 返回值契约 |

**预计新增**：约 60 条 FFI 测试

#### 2.2 属性测试（4 类核心不变量）

| 编号 | 模块 | 不变量 | 工具 |
|------|------|--------|------|
| P01 | CircuitBreaker | CLOSED→OPEN→HALF_OPEN→CLOSED 终态一致性 | Hypothesis |
| P02 | TokenBucket | tokens 永不超 capacity，rate 与消耗匹配 | Hypothesis |
| P03 | Idempotency | 并发 claim 同一 key 恰好一个成功 | Hypothesis + asyncio |
| P04 | TtlCache | 驱逐后 key 不存在，命中不超过总 set | Hypothesis |

**预计新增**：约 8 条属性测试

#### 2.3 虚拟时钟测试（Rust 侧 5 个时间依赖点）

| 编号 | 模块 | 测试 |
|------|------|------|
| T01 | CircuitBreaker | `#[tokio::test(start_paused = true)]` 验证 recovery_timeout 窗口 |
| T02 | TokenBucket | tokio pause 验证 token 补充速率 |
| T03 | TtlCache | tokio pause 验证 TTL 过期 |
| T04 | Idempotency | tokio pause 验证 TTL 过期回收 |
| T05 | RateLimiter | tokio pause 验证窗口边界 |

**预计新增**：约 15 条仿真测试

#### 2.4 模糊测试（3 个解析入口）

| 编号 | 目标 | 工具 |
|------|------|------|
| FU01 | envelope_builder JSON 解析 | cargo-fuzz |
| FU02 | rule_engine regex 编译 | cargo-fuzz |
| FU03 | app/schemas YAML 校验 | hypothesis from_type |

**预计新增**：3 个 fuzz 目标

#### 2.5 快照测试（序列化面）

| 编号 | 目标 | 工具 |
|------|------|------|
| SN01 | 34 种 Intent to_builtins | inline-snapshot |
| SN02 | Envelope 序列化 | inline-snapshot |
| SN03 | DispatchTrace JSON | inline-snapshot |
| SN04 | 事件 msgspec.Struct | inline-snapshot |

**预计新增**：约 38 条快照测试

### 批次 3：P1 缺口 — 新建/升级

| 编号 | 模块 | 场景 | 类型 |
|------|------|------|------|
| E01 | Saga | 全状态机测试（DONE/FAILED/COMPENSATED/COMPENSATE_FAILED） | 新建 |
| E02 | 健康检查 | /health/live vs /health/ready 分层语义 | 新建 |
| E03 | 进程管理 | Linux vs Windows 信号序列真子进程测试 | 新建 |
| E04 | 错误路径 | Python 侧异常传播测试（ER07-ER15） | 新建 |
| E05 | 边界值 | 阈值恰好/差一次、TTL 恰好到期、空/畸形输入 | 新建 |

**预计新增**：约 25 条

### 批次 4：门禁配置（P2 缺口）

| 编号 | 配置 | 行动 |
|------|------|------|
| CFG01 | check.ps1 | 添加 Rust/Go/fuzz 检查 + 突变阈值 |
| CFG02 | ruff.toml | 启用 S 组（flake8-bandit） |
| CFG03 | importlinter.ini | 添加 independence/forbidden 合约 |
| CFG04 | mutation_gate.ps1 | 扩范围 + 加存活率阈值 |
| CFG05 | pytest.ini | 添加 benchmark 对比 + Hypothesis 配置 |
| CFG06 | .coveragerc | 添加 monitoring/ 到 source |
| CFG07 | semgrep | 添加自定义规则（SQL 拼接、token 硬编码） |
| CFG08 | cargo-audit | 添加到 CI |
| CFG09 | govulncheck | 添加到 CI |
| CFG10 | cargo-deny | 添加到 CI |

### 批次 5：基建收尾

| 编号 | 行动 |
|------|------|
| INF01 | 抽取公共 fixture/builder（Envelope builder、Peer stub、clock injector） |
| INF02 | 创建 FFI 测试模板（`test_*_ffi.py` 骨架） |
| INF03 | 创建 Hypothesis 策略注册表 |
| INF04 | 创建 fuzz corpus 目录与 CI 集成 |
| INF05 | 创建快照 review 流程文档 |

---

## 冲突消解

| 冲突 | 消解 |
|------|------|
| test_idempotency.py 与 test_idempotency_fence.py 重复 | test_idempotency.py 为主，吸收 fence 文件 |
| test_concurrent.py 与 test_idempotency.py 并发测试重复 | test_idempotency.py 吸收并发测试 |
| test_dark_scenarios.py 与 test_rule.py 规则测试重复 | test_rule.py 吸收暗场景 |
| 快照 vs 精确断言（序列化面） | 快照钉整体形态 + 1-3 锚点字段精确断言 |

## 执行顺序

1. **批次 0**：毒化项（3 条非确定性修复）
2. **批次 1**：净室（删除 14 条 + 合并 20 条）
3. **批次 2.1**：FFI 契约补齐（60 条）
4. **批次 2.2**：属性测试（8 条）
5. **批次 2.3**：虚拟时钟仿真（15 条）
6. **批次 2.4**：模糊测试（3 个目标）
7. **批次 2.5**：快照测试（38 条）
8. **批次 3**：P1 缺口（25 条）
9. **批次 4**：门禁配置（10 项）
10. **批次 5**：基建收尾（5 项）

**预计总计新增**：约 146 条测试 + 10 项配置变更