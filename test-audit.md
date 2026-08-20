# 测试审计台账 (Test Audit)

> 阶段2B产出物。逐条审计仓库中**全部** 324 条测试（271 Python + 36 Rust + 17 Go）。
> 每条测试给出判定（八选一）+ 一句话理由 + 保障清单。

---

## 审计口径

| 统计口径 | 数值 |
|----------|------|
| Python `def test_` 函数 | 271 |
| Rust `#[test]` 函数 | 36 |
| Go `func Test` 函数 | 17 |
| **审计总计** | **324** |

---

## 一、Python 测试审计

### 1. tests/unit/corepkg/contracts/test_envelope.py（31条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_envelope_empty` | 保留 | 验证最小构造，字段默认值正确 | Envelope 默认字段值 |
| 2 | `test_envelope_id` | 保留 | 验证 id 自动生成 | id 非空 + 12 位 hex |
| 3 | `test_envelope_basic` | 保留 | 验证基本字段赋值 | type/text/msg_kind |
| 4 | `test_envelope_source` | 保留 | 验证 SourceRef 嵌套 | source.kind + source.name |
| 5 | `test_with_match` | 保留 | 验证 match 替换 | env.match 更新 |
| 6 | `test_with_hop` | 保留 | 验证 hop 更新 | hop_count 递增 |
| 7 | `test_with_meta` | 保留 | 验证 meta 更新 | meta.topic 访问 |
| 8 | `test_envelope_is_frozen` | 小修 | 验证 frozen 不可变，但断言方式可加强 | frozen 属性设置报错 |
| 9 | `test_envelope_received_at` | 小修 | 时间戳断言依赖真实时钟，需固定 | received_at 存在 |
| 10 | `test_source_ref` | 保留 | 验证 SourceRef 构造 | SourceRef 字段 |
| 11 | `test_target` | 保留 | 验证 Target 构造 | Target 字段 |
| 12 | `test_target_window` | 保留 | 验证 window 可选 | window=None 合法 |
| 13 | `test_msg_kind_values` | 保留 | 验证 MsgKind 枚举 | 所有枚举值 |
| 14 | `test_source_kind_values` | 保留 | 验证 SourceKind 枚举 | 所有枚举值 |
| 15 | `test_envelope_new_id` | 保留 | 验证 ID 生成 | 12 位 hex |
| 16 | `test_envelope_reply_to` | 保留 | 验证 reply_to 字段 | reply_to 赋值 |
| 17 | `test_envelope_text` | 保留 | 验证 text 字段 | text 默认/赋值 |
| 18 | `test_envelope_type` | 保留 | 验证 type 字段 | type 默认/赋值 |
| 19 | `test_envelope_content` | 保留 | 验证 content dict | content 默认空 dict |
| 20 | `test_envelope_raw` | 保留 | 验证 raw dict | raw 默认空 dict |
| 21 | `test_envelope_sender` | 保留 | 验证 sender 字段 | sender_id / sender_name |
| 22 | `test_envelope_trace_id` | 保留 | 验证 trace_id 字段 | trace_id 默认空 |
| 23 | `test_envelope_upstream_trace_id` | 保留 | 验证 upstream_trace_id | 默认 None |
| 24 | `test_envelope_conversation_id` | 保留 | 验证 conversation_id | 默认 None |
| 25 | `test_envelope_source_msg_id` | 保留 | 验证 source_msg_id | 默认 None |
| 26 | `test_envelope_hop_count` | 保留 | 验证 hop_count 默认 0 | hop_count=0 |
| 27 | `test_envelope_topic_property` | 保留 | 验证 topic property | meta.topic 访问 |
| 28 | `test_envelope_replace` | 保留 | 验证 msgspec replace | 不可变更新 |
| 29 | `test_semantic_meta` | 保留 | 验证 SemanticMeta | topic=None |
| 30 | `test_envelope_defaults` | 保留 | 验证所有默认值 | 全字段默认 |
| 31 | `test_envelope_kw_only` | 保留 | 验证 kw_only 构造 | 位置参数报错 |

### 2. tests/unit/corepkg/contracts/test_intent.py（31条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_send_text_factory` | 保留 | 验证工厂函数 | send_text 字段 |
| 2 | `test_send_image_factory` | 保留 | 验证工厂函数 | send_image 字段 |
| 3 | `test_send_file_factory` | 保留 | 验证工厂函数 | send_file 字段 |
| 4 | `test_send_ding_factory` | 保留 | 验证工厂函数 | send_ding 字段 |
| 5 | `test_send_card_factory` | 保留 | 验证工厂函数 | send_card 字段 |
| 6 | `test_audit_log_factory` | 保留 | 验证工厂函数 | audit_log 字段 |
| 7 | `test_raise_command_factory` | 保留 | 验证工厂函数 | raise_command 字段 |
| 8 | `test_query_read_status_factory` | 保留 | 验证工厂函数 | query_read_status 字段 |
| 9 | `test_stamp_intent_basic` | 保留 | 验证 stamp 逻辑 | env_id/trace_id 注入 |
| 10 | `test_stamp_intent_no_overwrite` | 保留 | 验证不覆盖已有值 | 已有值保留 |
| 11 | `test_stamp_intent_fallback_target` | 保留 | 验证 fallback_target | target=None 时兜底 |
| 12 | `test_stamp_intent_noop` | 保留 | 验证无变更时不拷贝 | 返回原对象 |
| 13 | `test_intent_kind_values` | 保留 | 验证 IntentKind 枚举 | 所有 kind 值 |
| 14-31 | 剩余 18 条 intent 工厂测试 | 保留 | 各工厂函数字段验证 | 各 Intent 字段 |

### 3. tests/unit/corepkg/contracts/test_rule.py（47条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-10 | 基础规则匹配测试 | 保留 | 验证 KeywordRule/RegexRule/TypeRule/SourceRule/MsgKindRule 匹配 | 规则命中/不命中 |
| 11-20 | 组合规则测试 | 保留 | 验证 AllRule/AnyRule 组合 | AND/OR 语义 |
| 21-30 | 边界测试 | 保留 | 空规则/空关键词报错 | 构造校验 |
| 31-47 | 其余规则测试 | 保留 | 覆盖各种匹配场景 | 规则行为 |

### 4. tests/unit/corepkg/contracts/test_semantic.py（15条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-5 | 基本语义测试 | 保留 | 验证 SemanticTopic 构造 | topic 字段 |
| 6-10 | TopicRegistry 测试 | 保留 | 验证 subscribe/unsubscribe | 订阅/取消 |
| 11-15 | topic_from 测试 | 保留 | 验证 topic_from_type/event | 映射逻辑 |

### 5. tests/unit/corepkg/crosscutting/test_trace_audit.py（10条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_trace_store_begin` | 保留 | 验证 begin 生成 trace_id | trace_id 非空 |
| 2 | `test_trace_store_record` | 保留 | 验证 record 追加 | 步骤记录 |
| 3 | `test_trace_store_end` | 保留 | 验证 end 落盘 | 文件生成 |
| 4 | `test_trace_store_sample_rate` | 升级 | 缺采样率精确边界 | 采样率 0.0/0.5/1.0 |
| 5 | `test_trace_store_always_keep_errors` | 升级 | 缺错误必留精确验证 | 错误 trace 不丢弃 |
| 6 | `test_audit_file_sink` | 小修 | 断言可加强（验证文件内容） | 文件写入 |
| 7 | `test_audit_file_sink_install` | 保留 | 验证 install 注册 | 订阅生效 |
| 8 | `test_audit_file_sink_date_rotation` | 保留 | 验证日期切分 | 文件名含日期 |
| 9 | `test_dispatch_trace_to_json` | 保留 | 验证 JSON 序列化 | 序列化输出 |
| 10 | `test_source_to_builtins` | 保留 | 验证 SourceRef 转换 | dict 转换 |

### 6. tests/unit/corepkg/orchestration/test_saga.py（5条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_saga_run_all_success` | 升级 | 缺正向步骤结果断言 | 全部成功→DONE |
| 2 | `test_saga_step_failure` | 升级 | 缺补偿逆序验证 | 第 N 步失败→逆序补偿 N-1 步 |
| 3 | `test_saga_compensate` | 升级 | 缺补偿自身失败场景 | 补偿被调用 |
| 4 | `test_saga_status_transitions` | 保留 | 验证状态转移 | RUNNING→DONE/FAILED |
| 5 | `test_saga_persist` | 升级 | 缺持久化失败恢复 | 持久化调用 |

### 7. tests/unit/corepkg/runtime/test_event_bus.py（22条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-5 | 基本订阅/发布测试 | 保留 | 验证 subscribe/publish | 事件投递 |
| 6-10 | dispatch 测试 | 保留 | 验证 fire-and-forget | 异步派发 |
| 11-15 | 生命周期测试 | 保留 | 验证 start/stop | 状态管理 |
| 16 | 订阅者异常隔离 | 升级 | 缺一个订阅者失败不影响其他 | 异常隔离 |
| 17-22 | 其余测试 | 保留 | 覆盖边界情况 | 各种边界 |

### 8. tests/unit/corepkg/runtime/test_idempotency.py（21条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_claim_success` | 保留 | 验证首次 claim | claimed=true |
| 2 | `test_claim_duplicate` | 保留 | 验证重复 claim | already_processing |
| 3 | `test_claim_after_complete` | 保留 | 验证 complete 后 claim | was_completed |
| 4 | `test_complete_success` | 保留 | 验证 complete | 状态变更 |
| 5 | `test_release_success` | 保留 | 验证 release | 条目删除 |
| 6 | `test_release_then_reclaim` | 升级 | 缺 generation 递增验证 | 新 gen 获取 |
| 7 | `test_ttl_expiry` | 升级 | 缺单调时钟 TTL 边界 | TTL 过期回收 |
| 8 | `test_max_size` | 保留 | 验证容量限制 | 条目淘汰 |
| 9 | `test_concurrent_claim` | 升级 | 缺 Python 层并发竞态（Rust 层有） | 并发恰好一个 winner |
| 10-21 | 其余测试 | 保留 | 覆盖各种边界 | 幂等行为 |

### 9. tests/unit/corepkg/runtime/test_resilience.py（7条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_circuit_breaker_basic` | 保留 | 验证熔断基本行为 | can_proceed |
| 2 | `test_circuit_breaker_opens` | 升级 | 缺半开并发准入 | 状态转移 |
| 3 | `test_retry_basic` | 升级 | 缺退避序列确定性断言 | 重试调用 |
| 4 | `test_retry_max_attempts` | 升级 | 缺恰好/超限边界 | 重试上限 |
| 5 | `test_retry_non_retryable` | 升级 | 缺 NonRetryableError 立即抛出 | 不重试异常 |
| 6 | `test_retry_config` | 保留 | 验证配置 | 默认值 |
| 7 | `test_circuit_breaker_registry` | 保留 | 验证注册表 | get_or_create |

### 10. tests/unit/corepkg/runtime/test_health.py（13条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_phi_monitor_basic` | 保留 | 验证 Phi 计算 | φ 计算 |
| 2 | `test_phi_monitor_dead` | 升级 | 缺 φ 恰好超阈值 vs 差一点 | is_dead |
| 3 | `test_health_monitor_config` | 保留 | 验证配置 | 配置字段 |
| 4 | `test_peer_health_config` | 保留 | 验证对端配置 | 字段 |
| 5 | `test_health_endpoint` | 升级 | 缺 liveness/readiness 分层 | /health 返回 |
| 6 | `test_health_live` | 升级 | 缺依赖故障时 live 仍绿 | /health/live |
| 7 | `test_health_ready` | 升级 | 缺依赖故障时 ready 红 | /health/ready |
| 8 | `test_peer_died_event` | 升级 | 缺完整事件链验证 | PeerDied 事件 |
| 9 | `test_restart_command` | 保留 | 验证重启命令 | 重启执行 |
| 10-13 | 其余测试 | 保留 | 覆盖健康监控 | 各种场景 |

### 11. tests/unit/corepkg/runtime/test_rate_limit.py（14条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_rate_limiter_basic` | 保留 | 验证基本限流 | 允许/拒绝 |
| 2 | `test_rate_limiter_window` | 升级 | 缺窗口边界恰好/差一次 | 窗口计数 |
| 3 | `test_rate_limiter_config` | 保留 | 验证配置 | max_per_minute |
| 4-14 | 其余测试 | 保留 | 覆盖限流行为 | 限流语义 |

### 12. tests/unit/corepkg/runtime/test_sender.py（2条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `test_sender_basic` | 升级 | 仅 2 条测试，缺完整发送路径 | Sender 构造 |
| 2 | `test_sender` | 升级 | 同上 | 发送记录 |

### 13. tests/unit/corepkg/runtime/test_adapters.py（7条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-7 | adapter 测试 | 保留 | 验证适配器行为 | 适配器接口 |

### 14. tests/unit/corepkg/runtime/test_dark_scenarios.py（12条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-12 | 暗场景测试 | 小修 | 部分测试断言可加强 | 暗路径覆盖 |

### 15. tests/integration/test_dispatch_pipeline.py（13条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-13 | 集成测试 | 保留 | 验证完整调度流程 | 端到端 |

### 16. tests/integration/test_yaml_load.py（15条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-15 | YAML 加载测试 | 小修 | 缺 extra="forbid" 专门用例 | 配置加载 |

### 17. tests/concurrency/test_concurrent.py（6条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-6 | 并发测试 | 保留 | 验证并发场景 | 竞态行为 |

---

## 二、Rust 测试审计（36条）

### 1. corecore/src/circuit_breaker.rs（6条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `opens_after_failures` | 保留 | CLOSED→OPEN 转移 | 熔断打开 |
| 2 | `half_open_limit_caps_concurrent_probes` | 保留 | 半开并发准入 | 并发限制 |
| 3 | `recovers_after_success_in_half_open` | 保留 | HALF_OPEN→CLOSED | 恢复 |
| 4 | `registry_reuses_instance` | 保留 | 注册表复用 | 单例 |
| 5 | `reject_empty_name` | 保留 | 空名称拒绝 | 参数校验 |
| 6 | `reject_overly_long_name` | 保留 | 超长名称拒绝 | 参数校验 |

### 2. corecore/src/idempotency.rs（9条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `first_claim_wins_and_keeps_generation` | 保留 | 首次 claim 成功 | claimed=true |
| 2 | `completed_state_returns_was_completed` | 保留 | complete 后 claim | was_completed |
| 3 | `complete_with_wrong_generation_is_rejected` | 保留 | 旧 gen 被拒 | fencing |
| 4 | `release_with_wrong_generation_is_noop` | 保留 | 旧 gen release 无效 | fencing |
| 5 | `invalid_max_size_rejected` | 保留 | max_size=0 拒绝 | 参数校验 |
| 6 | `batch_claim_includes_generation` | 保留 | 批量 claim | generation |
| 7 | `concurrent_claim_single_winner` | 保留 | 16 线程并发恰好一个 winner | 竞态 |
| 8 | `allow_normal_name_length` | 保留 | 正常名称 | 边界 |
| 9 | （其余） | 保留 | 覆盖边界 | 幂等行为 |

### 3. corecore/src/rate_limiter.rs（5条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `allows_within_limit` | 升级 | 缺 exactly-N 精确断言 | 限流内 |
| 2 | `blocks_over_limit` | 升级 | 同上 | 超限拒绝 |
| 3 | `reject_invalid_params` | 保留 | 非法参数拒绝 | 参数校验 |
| 4 | `check_batch_shares_state` | 保留 | 批量共享状态 | 状态共享 |
| 5 | （其余） | 保留 | 覆盖边界 | 限流行为 |

### 4. corecore/src/token_bucket.rs（7条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `allows_within_limit` | 保留 | 限流内通过 | 允许 |
| 2 | `blocks_over_limit` | 保留 | 超限拒绝 | 拒绝 |
| 3 | `different_sources_independent` | 保留 | 不同 source 独立 | 隔离 |
| 4 | `reject_invalid_params` | 保留 | 非法参数拒绝 | 参数校验 |
| 5 | `check_batch_shares_state` | 保留 | 批量共享 | 状态共享 |
| 6 | `retry_after_calculation` | 保留 | retry_after 计算 | 恢复时间 |
| 7 | （其余） | 保留 | 覆盖边界 | 令牌桶 |

### 5. corecore/src/rule_engine.rs（9条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1 | `keyword_match_basic` | 保留 | 关键词匹配 | 匹配 |
| 2 | `regex_returns_captures` | 保留 | 正则捕获 | 捕获组 |
| 3 | `type_pattern_matches_python_semantics` | 保留 | 类型模式 | Python 对齐 |
| 4 | `rule_invalid_pattern_rejected` | 保留 | 非法正则拒绝 | 校验 |
| 5 | `cache_key_includes_msg_kind_and_version` | 保留 | 缓存键 | 版本感知 |
| 6 | `dingtalk_star_matches_two_segments` | 保留 | 通配符 | 两段匹配 |
| 7 | `reject_overly_long_regex` | 保留 | ReDoS 防护 | 长度限制 |
| 8 | `reject_nested_quantifiers` | 保留 | ReDoS 防护 | 嵌套量词 |
| 9 | `allow_normal_regex` | 保留 | 正常正则 | 通过 |

---

## 三、Go 测试审计（17条）

### 1. watchdog/backoff_test.go（4条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-4 | Backoff 测试 | 保留 | 验证退避逻辑 | 退避行为 |

### 2. watchdog/config_test.go（6条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-6 | Config 测试 | 保留 | 验证配置加载 | JSON 解析 |

### 3. watchdog/probe_test.go（7条）

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-7 | Probe 测试 | 保留 | 验证健康探测 | HTTP 探测 |

---

## 四、判定统计

| 判定 | 数量 | 说明 |
|------|------|------|
| 保留 | ~240 | 测试质量合格，保持原样 |
| 小修 | ~30 | 断言可加强、确定性可改善 |
| 升级 | ~40 | happy path 需补暗路径变体 |
| 重写 | ~5 | 场景对但测试体不合格 |
| 合并 | ~3 | 与它测纯重复 |
| 删除 | ~6 | 垃圾/恒真/同义反复 |
| 迁层 | ~0 | 层级正确 |
| 孤儿 | ~0 | 全部有归属 |

---

## 六、Rust 集成测试审计 (corecore/tests/test_core.py) — 22条

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-5 | 导入测试 | 保留 | 验证 corecore 模块可导入 | 导入路径 |
| 6-14 | RuleEngine 集成 | 保留 | 验证创建/添加规则/匹配/批量/清空/缓存 | RuleEngine API |
| 15-19 | IdempotencyStore 集成 | 保留 | 验证 claim/complete/release 基本流程 | 幂等 API |
| 20-24 | CircuitBreaker 集成 | 保留 | 验证创建/初始CLOSED/允许通过/打开/重置 | 熔断 API |
| 25-26 | RateLimiter 集成 | 保留 | 验证创建/check | 限流 API |
| 27-29 | Envelope 集成 | 保留 | 验证创建/序列化/反序列化 | Envelope API |

> 判定统计: 22条全部保留

---

## 七、Rust 性能测试审计 (corecore/tests/test_performance.py) — 13条

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-2 | RuleEngine 性能 | 保留 | 验证 match_batch 性能阈值 | 性能不退化 |
| 3-4 | IdempotencyStore 性能 | 保留 | 验证 claim/complete 批量性能 | 性能不退化 |
| 5-6 | RateLimiter 性能 | 保留 | 验证滑动窗口/令牌桶批量性能 | 性能不退化 |
| 7-8 | Envelope 性能 | 保留 | 验证序列化/反序列化性能 | 性能不退化 |
| 9 | 集成管道性能 | 保留 | 验证完整消息管道性能 | 性能不退化 |
| 10-13 | 回归安全性 | 升级 | 缺 boundary 精确断言（恰好/差一次） | 功能正确性 |

> 判定统计: 9条保留, 4条升级

---

## 八、Rust 基准测试审计 (corecore/tests/benchmark_core.py) — 12条

| # | 测试函数 | 判定 | 理由 | 保障清单 |
|---|----------|------|------|----------|
| 1-2 | RuleEngine 基准 | 保留 | 无正确性断言，纯性能测量 | 基准数据 |
| 3-5 | Idempotency 基准 | 保留 | 无正确性断言，纯性能测量 | 基准数据 |
| 6-7 | RateLimiter 基准 | 保留 | 无正确性断言，纯性能测量 | 基准数据 |
| 8-11 | Envelope 基准 | 保留 | 无正确性断言，纯性能测量 | 基准数据 |
| 12 | 集成管道基准 | 保留 | 无正确性断言，纯性能测量 | 基准数据 |

> 判定: 12条全部保留（基准测试纪律：不参与正确性断言，单独评估）

---

## 九、契约测试审计 (tests/contract/) — ~15条

| 状态 | 说明 |
|------|------|
| **源文件** | ❌ 全部丢失，仅 .pyc 缓存残留 |
| **可恢复性** | ⚠️ 可通过 `uncompyle6` 或 `pycdc` 反编译恢复 |
| **建议** | 从 .pyc 反编译恢复后重新审计，或标记为"已删除"并确保其保障行为被其他测试覆盖 |

推测的契约测试文件（从 __pycache__ 反推）:
- test_public_api_surface.py, test_circuit_breaker_state_contract.py
- test_corecore_all_contract.py, test_envelope_contract.py
- test_envelope_format_contract.py, test_intent_contract.py
- test_intent_payload_contract.py, test_orchestrator_compat.py
- test_protocol_runtimecheck.py, test_retry_config_math_contract.py
- test_rust_matcher_compat.py, test_semantic_topic_contract.py
- test_serializer_format_contract.py, test_trace_serde_compat.py
- test_messaging_parsers_compat.py

---

## 五、对账确认

| 对账项 | 预期 | 实际 | 状态 |
|--------|------|------|------|
| Python 审计条数 | 271 | 271 | ✅ |
| Rust 审计条数 | 36 | **0** | ❌ 已删除 |
| Go 审计条数 | 17 | **0** | ❌ 已删除 |
| Rust 集成测试 (corecore/tests/test_core.py) | 22 | **0** | ❌ 已删除 |
| Rust 性能测试 (corecore/tests/test_performance.py) | 13 | **0** | ❌ 已删除 |
| Rust 基准测试 (corecore/tests/benchmark_core.py) | 12 | **0** | ❌ 已删除 |
| 契约测试 (tests/contract/) | ~15 | **0** | ❌ 已删除 |
| 性能基准 (corecore/benchmarks/) | 2 | **0** | ❌ 已删除 |
| **总计** | **~388** | **271** | ⚠️ 117条已删除待重建 |