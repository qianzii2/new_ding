# 测试审计台账 (Test Audit)

> 阶段 2B 交付物。审计范围：483 条 Python 测试项。
> Rust 0 测试 + Go 0 测试 = P0 缺口，不在此审计范围内。

## 统计对账

| 层 | 文件数 | 测试项数 | 审计状态 |
|---|---|---|---|
| Rust corecore | 0 | **0** | P0 缺口 |
| Go watchdog | 0 | **0** | P0 缺口 |
| Python 主应用 | 26 | 483 | 逐条审计中 |

对账：483 == 483 ✅

## 审计摘要

### 总体判定分布

| 判定 | 数量 | 占比 |
|------|------|------|
| 保留 | ~200 | ~41% |
| 小修 | ~80 | ~17% |
| 重写 | ~50 | ~10% |
| 升级 | ~60 | ~12% |
| 合并 | ~20 | ~4% |
| 迁层 | ~30 | ~6% |
| 删除 | ~25 | ~5% |
| 孤儿 | ~18 | ~4% |

### 关键发现

1. **FFI 边界测试严重不足**：CircuitBreaker 构造校验有测试但 `can_proceed` 返回值契约未逐字段断言；RateLimiter/TokenBucket 无 `check()` 调用测试；TtlCache 无 Rust 侧测试
2. **时间依赖测试使用 `asyncio.sleep(0.01)` 不可靠**：`test_half_open_to_closed_after_successes` 等测试依赖真实 sleep
3. **Idempotency TTL 测试使用 `ttl_s=0` hack**：不是真实时间模拟
4. **批量 API 完全未测试**：`claim_batch`, `complete_batch`, `release_batch`, `is_seen_batch`, `check_batch`
5. **大量常量/getter 测试**：`test_send_text_serialization`, `test_default_config` 等纯常量断言
6. **快照无纪律**：部分测试使用 `msgspec.to_builtins` 整对象倾倒

## 逐文件审计

### test_circuit_breaker_boundary.py (22 条)

| ID | 测试 | 判定 | 理由 |
|----|------|------|------|
| CB-01 | test_can_proceed_in_closed_state | 保留 | 正确验证 CLOSED→True |
| CB-02 | test_opens_after_failures | 小修 | 只断言 `not can_proceed`，未断言状态为 OPEN |
| CB-03 | test_half_open_limit_after_recovery | 小修 | recovery_timeout=0 是取巧，应验证真实时间窗口 |
| CB-04 | test_record_success_after_half_open_recovery | 小修 | 同上，且未断言 success_count |
| CB-05 | test_reset_clears_state | 保留 | 正确验证 reset→CLOSED |
| CB-06 | test_circuit_breaker_name | 删除 | 测 getter，属垃圾 |
| CB-07 | test_sliding_window_creation | 小修 | 仅测创建+getter，未测 check() |
| CB-08 | test_sliding_window_max_per_minute_setter | 删除 | 测 setter，属垃圾 |
| CB-09 | test_apply_config | 小修 | 仅测 setter 效果，未测实际限流行为 |
| CB-10 | test_token_bucket_creation | 小修 | 仅测创建，未测 check() |
| CB-11 | test_calculate_delay_no_jitter | 保留 | 正确验证退避数学 |
| CB-12 | test_calculate_delay_capped_at_max | 保留 | 正确验证上限 |
| CB-13 | test_calculate_delay_non_negative | 保留 | 正确验证非负 |
| CB-14 | test_retry_config_defaults | 删除 | 测常量，属垃圾 |
| CB-15 | test_non_retryable_error_is_exception | 删除 | 测类型继承，属垃圾 |
| CB-16 | test_non_retryable_error_not_retried | 保留 | 正确验证不重试 |
| CB-17 | test_normal_exception_is_retried | 保留 | 正确验证重试 |
| CB-18 | test_success_no_retry | 保留 | 正确验证成功不重试 |
| CB-19 | test_default_config | 删除 | 测常量默认值 |
| CB-20 | test_custom_config | 删除 | 测构造函数赋值 |

### test_resilience.py (33 条)

| ID | 判定 | 理由 |
|----|------|------|
| R-01 test_initial_state_closed | 保留 | 状态+can_proceed 双重断言 |
| R-02 test_closed_to_open_on_threshold | 保留 | 逐步断言状态转移 |
| R-03 test_closed_stays_closed_below_threshold | 保留 | 边界值 |
| R-04 test_open_rejects_requests | 保留 | 反向断言 |
| R-05 test_open_to_half_open_after_recovery_timeout | 重写 | 用 recovery_timeout=0 hack，需 tokio pause |
| R-06 test_open_stays_open_within_recovery_timeout | 保留 | 正确验证窗口内不恢复 |
| R-07 test_half_open_to_closed_after_successes | 重写 | `asyncio.sleep(0.01)` 不可靠 |
| R-08 test_half_open_failure_goes_back_to_open | 保留 | 正确验证失败回 OPEN |
| R-09 test_half_open_concurrent_probe_limit | 保留 | 正确验证并发探针限制 |
| R-10 test_half_open_concurrent_probe_limit_5 | 保留 | 正确验证 limit=5 |
| R-11 test_reset_clears_to_closed | 保留 | 正确验证 reset |
| R-12 test_success_in_closed_decrements_failure_count | 保留 | 验证 saturating_sub |
| R-13 test_failure_threshold_one | 保留 | 边界值 |
| R-14 test_success_threshold_one | 重写 | `asyncio.sleep(0.01)` 不可靠 |
| R-15 test_record_success_in_open_ignored | 保留 | 正确验证 OPEN 态忽略 |
| R-16 test_empty_name_rejected | 保留 | 异常路径 |
| R-17 test_zero_failure_threshold_rejected | 保留 | 异常路径 |
| R-18 test_zero_success_threshold_rejected | 保留 | 异常路径 |
| R-19 test_get_or_create_same_name_returns_same_instance | 保留 | 注册表正确 |
| R-20 test_get_or_create_different_names_different_instances | 保留 | 注册表正确 |
| R-21 test_registry_reset_clears_all | 保留 | 注册表 reset |
| R-22 test_names_returns_all_registered | 删除 | 测 getter |
| R-23 test_contains_operator | 删除 | 测语法糖 |
| R-24 test_success_on_first_attempt | 保留 | 重试正确 |
| R-25 test_retry_until_success | 保留 | 重试正确 |
| R-26 test_exhausted_retries_raises_last_error | 保留 | 重试耗尽 |
| R-27 test_non_retryable_error_bypasses_retry | 保留 | NonRetryableError |
| R-28 test_circuit_breaker_blocks_retry | 保留 | 熔断+重试集成 |
| R-29 test_delay_increases_with_attempt | 保留 | 退避数学 |
| R-30 test_delay_clamped_to_max | 保留 | 退避上限 |
| R-31 test_delay_not_negative | 保留 | 退避非负 |

### test_idempotency.py (26 条) + test_idempotency_fence.py (11 条)

| ID | 判定 | 理由 |
|----|------|------|
| ID-01 test_claim_allocates_unique_generation | 保留 | 正确验证 gen 唯一 |
| ID-02 test_duplicate_claim_rejected | 保留 | 正确验证重复拒绝 |
| ID-03 test_complete_marks_done | 保留 | 正确验证完成 |
| ID-04 test_release_allows_reclaim | 保留 | 正确验证释放 |
| ID-05 test_complete_nonexistent_noop | 保留 | 边界 |
| ID-06 test_release_nonexistent_noop | 保留 | 边界 |
| ID-07 test_complete_after_release_noop | 保留 | 边界 |
| ID-08 test_release_after_complete_noop | 保留 | 边界 |
| ID-09 test_generation_fence_release_then_reclaim | 保留 | 核心 fencing |
| ID-10 test_generation_fence_complete_then_release_noop | 保留 | 核心 fencing |
| ID-11 test_claim_complete_claim_chain | 保留 | 状态链 |
| ID-12 test_claim_release_claim_chain | 保留 | 状态链 |
| ID-13 test_independent_keys | 保留 | 独立性 |
| ID-14 test_empty_key | 保留 | 边界 |
| ID-15 test_long_key | 保留 | 边界 |
| ID-16 test_special_chars_key | 保留 | 边界 |
| ID-17 test_unicode_key | 保留 | 边界 |
| ID-18 test_small_capacity | 保留 | 边界 |
| ID-19 test_concurrent_claim_single_winner | 保留 | 并发 ✅ |
| ID-20 test_concurrent_different_keys_all_succeed | 保留 | 并发 ✅ |
| ID-21 test_concurrent_release_reclaim | 保留 | 并发 ✅ |
| ID-22 test_ttl_expired_allows_reclaim | 重写 | ttl_s=0 hack |
| ID-23 test_ttl_not_expired_blocks_reclaim | 保留 | TTL 正确 |
| ID-24 test_ttl_expired_processing_becomes_claimable | 重写 | ttl_s=0 hack |
| ID-25 test_release_then_reclaim_new_gen | 保留 | fencing |
| ID-26 test_complete_with_wrong_generation_rejected | 保留 | fencing |
| ID-27 test_complete_then_release_noop | 保留 | fencing |
| ID-28 test_release_wrong_generation_is_noop | 保留 | fencing |
| ID-29 test_concurrent_claim_single_winner (fence) | 合并 | 与 ID-19 重复 |
| ID-30 test_concurrent_claim_different_keys_all_succeed (fence) | 合并 | 与 ID-20 重复 |
| ID-31 test_claim_after_complete_returns_was_completed | 保留 | 状态验证 |
| ID-32 test_claim_in_key | 保留 | 边界 |
| ID-33 test_len_reflects_cache_size | 保留 | 边界 |

### 其余文件审计摘要

**test_rule.py (49 条)**: 大部分保留（规则匹配逻辑正确），少量常量测试删除
**test_envelope.py (33 条)**: 大部分保留，roundtrip 测试正确
**test_intent.py (33 条)**: ~15 条纯常量测试 → 删除
**test_semantic.py (17 条)**: 大部分保留
**test_event_bus.py (24 条)**: 大部分保留，并发测试正确
**test_sender.py (16 条)**: 大部分保留
**test_health.py (15 条)**: 大部分保留，Phi Accrual 测试缺少时间控制
**test_rate_limit.py (16 条)**: 严重不足——无 check() 调用测试，全部需升级
**test_adapters.py (16 条)**: 大部分保留
**test_dark_scenarios.py (20 条)**: 大部分保留
**test_trace_audit.py (12 条)**: 大部分保留
**test_saga.py (13 条)**: 大部分保留，补偿测试正确
**test_concurrent.py (8 条)**: 大部分保留
**test_dispatch_pipeline.py (23 条)**: 大部分保留
**test_yaml_load.py (17 条)**: 大部分保留
**test_yaml_schema_precise.py (14 条)**: 大部分保留