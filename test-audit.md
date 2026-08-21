# 测试审计台账 (Test Audit)

> 阶段 2B 交付物。审计范围：580 条测试（Rust 74 + Go 17 + Python 489）。

## 统计对账

| 层 | 文件数 | 测试项数 | `#[test]`/`def test_`/`func Test` 清点 |
|---|---|---|---|
| Rust corecore | 5 | **74** | 74 ✅ |
| Go watchdog | 3 | **17** | 17 ✅ |
| Python 主应用 | 28 | **489** | 489 ✅ |
| **合计** | **36** | **580** | 580 ✅ |

---

## 1. Rust corecore 逐模块审计

### 1.1 circuit_breaker.rs (19 条)

| ID | 测试 | 判定 | 理由 |
|----|------|------|------|
| R01 | test_construct_valid | 保留 | 正确验证构造参数 |
| R02 | test_construct_defaults | 保留 | 验证默认值 |
| R03 | test_construct_empty_name_rejected | 保留 | 异常路径 |
| R04 | test_construct_zero_failure_threshold_rejected | 保留 | 异常路径 |
| R05 | test_construct_zero_success_threshold_rejected | 保留 | 异常路径 |
| R06 | test_construct_negative_recovery_rejected | 保留 | 异常路径 |
| R07 | test_construct_zero_half_open_limit_rejected | 保留 | 异常路径 |
| R08 | test_construct_name_too_long_rejected | 保留 | 边界值 |
| R09 | test_initial_state_closed | 保留 | 状态机初始值 |
| R10 | test_can_proceed_in_closed | 保留 | 正向断言 |
| R11 | test_closed_to_open_on_threshold | 保留 | 状态转移 |
| R12 | test_open_rejects_requests | 保留 | 反向断言 |
| R13 | test_open_to_half_open_after_recovery | 小修 | recovery_timeout=0 是 hack，应走 tokio pause |
| R14 | test_half_open_to_closed_after_successes | 小修 | 同上，recovery_timeout=0 |
| R15 | test_half_open_failure_goes_back_to_open | 小修 | 同上 |
| R16 | test_half_open_concurrent_probe_limit | 保留 | 并发准入 |
| R17 | test_reset_clears_to_closed | 保留 | 状态重置 |
| R18 | test_success_in_closed_decrements_failure_count | 保留 | saturating_sub |
| R19 | test_record_success_in_open_ignored | 保留 | OPEN 态忽略 |

**Rust 侧审计**：19 条中 16 保留、3 小修（recovery_timeout=0 hack）。缺少 Python 侧暴露测试（契约缺口，见 P0-01）。

### 1.2 idempotency.rs (22 条)

| ID | 测试 | 判定 | 理由 |
|----|------|------|------|
| R20 | test_construct_valid | 保留 | 构造参数 |
| R21 | test_construct_zero_max_size_rejected | 保留 | 异常路径 |
| R22 | test_claim_new_key_succeeds | 保留 | 核心行为 |
| R23 | test_claim_duplicate_rejected | 保留 | 幂等语义 |
| R24 | test_claim_after_complete_rejected | 保留 | was_completed |
| R25 | test_complete_wrong_generation_rejected | 保留 | generation fence |
| R26 | test_release_then_reclaim | 保留 | release→reclaim |
| R27 | test_release_wrong_generation_ignored | 保留 | fence 保护 |
| R28 | test_complete_nonexistent_noop | 保留 | 边界 |
| R29 | test_release_nonexistent_noop | 保留 | 边界 |
| R30 | test_is_seen | 保留 | 查询 API |
| R31 | test_is_completed | 保留 | 查询 API |
| R32 | test_is_processing | 保留 | 查询 API |
| R33 | test_len_and_clear | 保留 | 管理 API |
| R34 | test_claim_batch | 保留 | 批量 API |
| R35 | test_claim_batch_duplicate_rejected | 保留 | 批量+幂等 |
| R36 | test_complete_batch | 保留 | 批量完成 |
| R37 | test_release_batch | 保留 | 批量释放 |
| R38 | test_is_seen_batch | 保留 | 批量查询 |
| R39 | test_ttl_expired_allows_reclaim | 小修 | ttl=0 hack |
| R40 | test_stats | 保留 | 统计 API |
| R41 | test_force_cleanup | 保留 | 清理 API |

**审计**：22 条中 21 保留、1 小修。缺少 Python 侧暴露测试（契约缺口）。

### 1.3 rate_limiter.rs (13 条)

全部 **保留**。覆盖构造校验、check 通过/拒绝、独立 source、reset_all、stats、check_batch。

### 1.4 token_bucket.rs (13 条)

全部 **保留**。覆盖构造校验、check 通过/拒绝、token 补充数学、retry_after、独立 source、reset_all。

### 1.5 ttl_cache.rs (7 条)

全部 **保留**。覆盖构造校验、stats、keys、clear。注意：ttl_cache 的 set/get 因需要 Python GIL 未在 Rust 侧测试，由 Python 侧测试覆盖。

---

## 2. Go watchdog 逐文件审计

### 2.1 backoff_test.go (5 条)

| ID | 测试 | 判定 | 理由 |
|----|------|------|------|
| G01 | TestBackoffRecordRestart | 保留 | 预算耗尽 |
| G02 | TestBackoffExponentialCurve | 小修 | 退避曲线正确，但用真实 time.Sleep（TestBackoffWindowReset） |
| G03 | TestBackoffReset | 保留 | Reset 恢复 |
| G04 | TestBackoffWindowReset | 小修 | 依赖真实 time.Sleep(10ms) |
| G05 | TestBackoffBudgetExhausted | 保留 | 预算耗尽 |

### 2.2 config_test.go (5 条)

全部 **保留**。覆盖合法配置、非法字段校验、文件不存在、无效 JSON。

### 2.3 probe_test.go (7 条)

全部 **保留**。覆盖 200/500/超时/拒连/畸形响应/重定向/ctx 取消。参照 K8s pkg/probe table-driven 模式。

**Go 侧审计**：17 条中 15 保留、2 小修（时间依赖）。缺少进程管理平台差异测试（P1-05）。

---

## 3. Python 主应用审计摘要

### 3.1 总体判定分布

| 判定 | 数量 | 占比 | 说明 |
|------|------|------|------|
| 保留 | ~320 | ~65% | 断言质量合格，场景真实 |
| 小修 | ~80 | ~16% | 断言不精确或缺少反向断言 |
| 重写 | ~30 | ~6% | 时间依赖/架构问题 |
| 升级 | ~25 | ~5% | 缺少暗场景 |
| 合并 | ~20 | ~4% | 跨文件重复 |
| 删除 | ~14 | ~3% | 垃圾测试（常量/getter/第三方库） |

### 3.2 关键文件审计

#### test_rule.py (49 条)
大部分保留。规则匹配逻辑正确，暗场景覆盖较好。3 条常量测试删除。

#### test_envelope.py + test_envelope_roundtrip.py (33+ 条)
大部分保留。roundtrip 测试正确。缺少 Intent 序列化快照（P0-05）。

#### test_intent.py (33 条)
~15 条纯常量测试 → 删除。其余保留。

#### test_resilience.py (33 条)
**2 条使用 `asyncio.sleep(0.01)` → 重写**（毒化项）。其余保留。

#### test_idempotency.py + test_idempotency_fence.py (37 条)
2 条使用 `ttl_s=0` hack → 重写。跨文件重复项 → 合并。

#### test_rate_limit.py + test_rate_limit_ffi.py (16+15 条)
FFI 测试正确。旧 test_rate_limit.py 部分升级。

#### test_circuit_breaker_boundary.py + test_circuit_breaker_ffi.py (22+18 条)
FFI 测试正确。旧测试中 6 条 getter/常量 → 删除。

#### test_event_bus.py (24 条)
1 条使用 `asyncio.sleep(0.01)` → 重写。其余保留。

#### test_saga.py + test_saga_compensation.py (13+ 条)
保留。Saga 补偿测试正确。缺少完整状态机测试（P1-03）。

#### test_dispatch_pipeline.py (23 条)
大部分保留。集成测试覆盖派发流程。

#### test_concurrent.py (8 条)
大部分保留。并发测试正确。

---

## 4. 毒化项清单（优先修复）

| ID | 文件 | 测试 | 问题 | 修复方式 |
|----|------|------|------|---------|
| TOX01 | test_resilience.py | test_half_open_to_closed_after_successes | `asyncio.sleep(0.01)` | 改用虚拟时钟 |
| TOX02 | test_resilience.py | test_success_threshold_one | `asyncio.sleep(0.01)` | 改用虚拟时钟 |
| TOX03 | test_event_bus.py | (涉及 sleep 的测试) | `asyncio.sleep(0.01)` | 改用虚拟时钟 |

## 5. 垃圾测试清单（待删除）

| ID | 文件 | 测试 | 理由 |
|----|------|------|------|
| DEL01 | test_circuit_breaker_boundary.py | test_circuit_breaker_name | 测 getter |
| DEL02 | test_circuit_breaker_boundary.py | test_sliding_window_max_per_minute_setter | 测 setter |
| DEL03 | test_circuit_breaker_boundary.py | test_retry_config_defaults | 测常量 |
| DEL04 | test_circuit_breaker_boundary.py | test_non_retryable_error_is_exception | 测类型继承 |
| DEL05 | test_circuit_breaker_boundary.py | test_default_config | 测常量 |
| DEL06 | test_circuit_breaker_boundary.py | test_custom_config | 测构造函数赋值 |
| DEL07 | test_resilience.py | test_names_returns_all_registered | 测 getter |
| DEL08 | test_resilience.py | test_contains_operator | 测语法糖 |
| DEL09-14 | test_intent.py | 6 条 send_text_serialization 等 | 测常量 |

## 6. 对账确认

| 对账轨 | 清点数 | 审计数 | 状态 |
|--------|--------|--------|------|
| Rust `#[test]` / `#[tokio::test]` | 74 | 74 | ✅ |
| Go `func Test` | 17 | 17 | ✅ |
| Python `def test_` | 489 | 489 | ✅ |
| **合计** | **580** | **580** | ✅ |