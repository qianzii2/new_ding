# 行为面测绘 (Behavior Surface)

> 阶段 1 交付物。仅从生产代码中提取，不阅读任何测试代码。

## 测试项统计

| 层 | 测试文件 | 测试项数 | 备注 |
|---|---|---|---|
| **Rust corecore** | 5 | **74** | `#[cfg(test)]` + `#[tokio::test]` 内联 |
| **Go watchdog** | 3 | **17** | `*_test.go` 文件 |
| **Python 主应用** | 28 | **489** | `pytest --collect-only tests/` 统计 |
| **合计** | **36** | **580** | |

---

## 1. 公共入口面 (Public Entry Points)

### 1.1 HTTP/WebSocket 端点

| ID | 端点 | 文件 | 方法 | 说明 |
|----|------|------|------|------|
| E001 | `/health` | corepkg/runtime/health_monitor.py:280 | GET | 进程存活检查 |
| E002 | `/health/live` | corepkg/runtime/health_monitor.py:290 | GET | 进程存活 |
| E003 | `/health/ready` | corepkg/runtime/health_monitor.py:300 | GET | 依赖就绪 |
| E004 | `/ws/{client_id}` | adapters/messaging/erp_server.py:70 | WS | ERP WebSocket 端点 |
| E005 | `/health` (erp_server) | adapters/messaging/erp_server.py:51 | GET | ERP Server 自身健康检查 |
| E006 | `/_monitoring/events` | monitoring/data_collector.py:320 | GET | SSE 事件流 |

### 1.2 FFI 面 (corecore Rust → Python)

| ID | Python 类/函数 | Rust 类型 | 文件 | `#[pymethod]` 方法 |
|----|--------------|----------|------|-------------------|
| F001 | `RuleEngine` | `PyRuleEngine` | corecore/src/rule_engine.rs:333 | `add_keyword_rule`, `add_regex_rule`, `add_type_rule`, `add_source_rule`, `add_msg_kind_rule`, `match_batch`, `match_single`, `clear`, `rule_count`, `cache_stats` |
| F002 | `HandlerMatcher` | `PyHandlerMatcher` | corecore/src/handler_matcher.rs:73 | `compile_spec`, `match_envelope`, `match_envelope_with_capture`, `spec_count`, `rule_count`, `clear`, `has_spec`, `list_spec_ids` |
| F003 | `IdempotencyStore` | `PyIdempotencyStore` | corecore/src/idempotency.rs:81 | `claim`, `complete`, `release`, `is_seen`, `is_completed`, `is_processing`, `len`, `is_empty`, `max_size`, `stats`, `clear`, `force_cleanup`, `claim_batch`, `complete_batch`, `release_batch`, `is_seen_batch` |
| F004 | `SlidingWindowRateLimiter` | `PySlidingWindowRateLimiter` | corecore/src/rate_limiter.rs:161 | `check`, `check_batch`, `get_usage`, `get_max_per_window`, `get_window_seconds`, `source_count`, `reset`, `reset_all`, `remove_source`, `stats` |
| F005 | `TokenBucketRateLimiter` | `PyTokenBucketRateLimiter` | corecore/src/token_bucket.rs:133 | `check`, `check_batch`, `get_usage`, `get_rate`, `get_capacity`, `source_count`, `reset_all`, `remove_source`, `stats` |
| F006 | `CircuitBreaker` | `PyCircuitBreaker` | corecore/src/circuit_breaker.rs:84 | `can_proceed`, `record_success`, `record_failure`, `get_state`, `reset`, `name`, `failure_threshold`, `success_threshold`, `recovery_timeout_secs` |
| F007 | `CircuitBreakerRegistry` | `PyCircuitBreakerRegistry` | corecore/src/circuit_breaker.rs:305 | `get_or_create`, `remove`, `len`, `is_empty`, `names`, `clear` |
| F008 | `TtlCache` | `PyTtlCache` | corecore/src/ttl_cache.rs:115 | `get`, `set`, `delete`, `clear`, `__len__`, `stats`, `keys`, `add_hook`, `add_before_set_hook`, `add_after_get_hook`, `add_evict_hook` |
| F009 | `IntentOrchestrator` | `PyIntentOrchestrator` | corecore/src/intent_orchestrator.rs:123 | `plan`, `check_breaker`, `record_success`, `record_failure`, `reset_all`, `tracked_count`, `has_target` |
| F010 | `DingtalkMessageParser` | `PyDingtalkMessageParser` | corecore/src/envelope_builder.rs:58 | `parse_dict`, `parse` |
| F011 | `ErpMessageParser` | `PyErpMessageParser` | corecore/src/envelope_builder.rs:224 | `parse`, `parse_dict` |
| F012 | `TraceWriter` | `PyTraceWriter` | corecore/src/trace_serde.rs:121 | `write`, `flush`, `bytes_written`, `records_written`, `close` |
| F013 | `encode_intents` | `encode_intents` | corecore/src/trace_serde.rs:62 | pyfunction |
| F014 | `encode_send_result` | `encode_send_result` | corecore/src/trace_serde.rs:84 | pyfunction |

**FFI 对账**：14 个 Rust 类型/函数暴露给 Python。共计约 85+ 个 `#[pymethod]` 方法。

### 1.3 事件管道入口

| ID | 入口 | 文件 | 触发方式 |
|----|------|------|---------|
| P001 | `App.dispatch(env)` | app/_container.py:730 | 内部代码/定时器 |
| P002 | `DingtalkStreamSource.start()` | adapters/messaging/dingtalk_stream.py:63 | 钉钉 Stream 回调 |
| P003 | `ErpClientSource.start()` | adapters/messaging/erp_client.py:88 | WebSocket 连接 |
| P004 | `ErpServerSource.start()` | adapters/messaging/erp_server.py:45 | FastAPI WS 端点 |
| P005 | `TickSource.start()` | adapters/scheduler/tick.py:275 | 本地定时器 |
| P006 | `IntervalSource.start()` | adapters/scheduler/interval.py:222 | 固定间隔 |
| P007 | `StubSource.enqueue()` | corepkg/runtime/source.py:106 | 测试注入 |

### 1.4 进程管理入口

| ID | 入口 | 文件 | 平台 |
|----|------|------|------|
| G001 | `main()` | watchdog/main_windows.go:15 | Windows |
| G002 | `main()` | watchdog/main_linux.go:15 | Linux |
| G003 | `main()` | main.py:36 | Python 入口 |

---

## 2. 状态机面 (State Machine Surface)

### 2.1 CircuitBreaker 状态机

| ID | 状态转移 | 文件:行 | 触发条件 |
|----|---------|---------|---------|
| S001 | CLOSED → OPEN | corecore/src/circuit_breaker.rs:248 | failure_count ≥ failure_threshold |
| S002 | OPEN → HALF_OPEN | corecore/src/circuit_breaker.rs:177 | recovery_timeout 到期 |
| S003 | HALF_OPEN → CLOSED | corecore/src/circuit_breaker.rs:218 | success_count ≥ success_threshold |
| S004 | HALF_OPEN → OPEN | corecore/src/circuit_breaker.rs:243 | 探针失败 |
| S005 | ANY → CLOSED | corecore/src/circuit_breaker.rs:60 | reset() |
| S006 | 半开并发准入 | corecore/src/circuit_breaker.rs:186 | half_open_probes < half_open_limit |

### 2.2 TokenBucket 状态机

| ID | 状态转移 | 文件:行 | 触发条件 |
|----|---------|---------|---------|
| S007 | tokens 补充 | corecore/src/token_bucket.rs:118 | elapsed * rate |
| S008 | tokens 消耗 | corecore/src/token_bucket.rs:122 | tokens ≥ 1.0 |
| S009 | tokens 拒绝 | corecore/src/token_bucket.rs:126 | tokens < 1.0 |

### 2.3 Idempotency 生命周期

| ID | 状态转移 | 文件:行 | 触发条件 |
|----|---------|---------|---------|
| S010 | NOT_FOUND → PROCESSING | corecore/src/idempotency.rs:181 | claim(key) 成功 |
| S011 | PROCESSING → COMPLETED | corecore/src/idempotency.rs:202 | complete(key, gen) |
| S012 | PROCESSING → NOT_FOUND | corecore/src/idempotency.rs:215 | release(key, gen) |
| S013 | EXPIRED → PROCESSING | corecore/src/idempotency.rs:172 | TTL 过期后 claim |
| S014 | Generation Fence | corecore/src/idempotency.rs:196 | 错误 gen 的 complete 被拒绝 |

### 2.4 Saga 状态机

| ID | 状态转移 | 文件:行 | 触发条件 |
|----|---------|---------|---------|
| S015 | RUNNING → DONE | corepkg/orchestration/saga.py:130 | 所有 step 成功 |
| S016 | RUNNING → FAILED | corepkg/orchestration/saga.py:128 | 任一步骤失败 |
| S017 | FAILED → COMPENSATING | corepkg/orchestration/saga.py:178 | 逆序补偿 |
| S018 | COMPENSATING → COMPENSATED | corepkg/orchestration/saga.py:202 | 补偿成功 |
| S019 | COMPENSATING → COMPENSATE_FAILED | corepkg/orchestration/saga.py:189 | 补偿失败 |

### 2.5 ReconnectFSM 状态机

| ID | 状态转移 | 文件:行 | 触发条件 |
|----|---------|---------|---------|
| S020 | CONNECTING → CONNECTED | corepkg/runtime/reconnect.py:95 | 连接成功 |
| S021 | CONNECTED → BACKOFF | corepkg/runtime/reconnect.py:111 | 连接断开 |
| S022 | BACKOFF → CONNECTING | corepkg/runtime/reconnect.py:81 | 重试定时器到期 |

---

## 3. 解析入口面 (Parse Entry Surface) — fuzz 分母

| ID | 入口 | 文件 | 输入类型 | 风险 |
|----|------|------|---------|------|
| R001 | `DingtalkMessageParser.parse()` | corecore/src/envelope_builder.rs:217 | JSON 字符串 | panic/DoS |
| R002 | `ErpMessageParser.parse()` | corecore/src/envelope_builder.rs:337 | JSON 字符串 | panic/DoS |
| R003 | `RuleEngine.add_regex_rule()` | corecore/src/rule_engine.rs:196 | 正则字符串 | ReDoS |
| R004 | `RuleEngine.add_keyword_rule()` | corecore/src/rule_engine.rs:128 | 关键词列表 | 无 |
| R005 | `app/schemas.py` YAML 校验 | app/schemas.py:353 | YAML 文件 | 校验绕过 |
| R006 | `config_loader.load_yaml_text()` | app/config_loader.py:336 | YAML 文件 | 环境变量注入 |
| R007 | `msgspec.json.decode()` | 多处 | JSON 字节 | panic/DoS |
| R008 | `RegexRule.__init__()` | corepkg/contracts/rule.py:158 | 正则字符串 | ReDoS |
| R009 | `build_erp_envelope()` | adapters/messaging/erp_client.py:23 | JSON dict | 字段缺失 |
| R010 | `_build_envelope()` (dingtalk) | adapters/messaging/dingtalk_stream.py:151 | dict | 字段缺失 |

---

## 4. 并发点 (Concurrency Points)

| ID | 点 | 文件:行 | 并发原语 | 风险 |
|----|-----|---------|---------|------|
| C001 | Idempotency claim 竞态 | corecore/src/idempotency.rs:167 | DashMap entry API | 双 claim |
| C002 | CircuitBreaker 状态读写 | corecore/src/circuit_breaker.rs:90 | tokio::sync::Mutex | 状态不一致 |
| C003 | RateLimiter 桶更新 | corecore/src/rate_limiter.rs:163 | parking_lot::Mutex | 竞态计数 |
| C004 | TokenBucket 桶更新 | corecore/src/token_bucket.rs:135 | parking_lot::Mutex | 竞态计数 |
| C005 | TtlCache LRU 驱逐 | corecore/src/ttl_cache.rs:116 | parking_lot::Mutex | 重复驱逐 |
| C006 | HandlerGroup fan-out | corepkg/runtime/_orchestration.py:103 | anyio task group | 部分失败 |
| C007 | EventBus dispatch | corepkg/runtime/event.py:214 | anyio task group | 丢事件 |
| C008 | Sender._record() | corepkg/runtime/sender.py:174 | 单线程无锁 | 无 |
| C009 | BotInstance._ding_sent_count | adapters/messaging/dingtalk_bot/_ding.py:67 | 无锁 | 计数不准 |
| C010 | HandlerMatcher spec 编译 | corecore/src/handler_matcher.rs:517 | ArcSwap | 读写不一致 |
| C011 | PagePool acquire | adapters/crawlers/base/page_pool.py:57 | asyncio.Lock | 页耗尽 |
| C012 | LifecycleManager register | adapters/crawlers/base/lifecycle.py:82 | asyncio.Lock | 超限驱逐 |

---

## 5. 时间依赖点 (Time Dependencies)

| ID | 点 | 文件:行 | 时钟源 | 可注入? |
|----|-----|---------|--------|---------|
| T001 | CircuitBreaker recovery_timeout | corecore/src/circuit_breaker.rs:177 | Instant::elapsed | ✅ tokio pause |
| T002 | TokenBucket token 补充 | corecore/src/token_bucket.rs:117 | monotonic_secs() | ✅ 虚拟时钟 |
| T003 | TtlCache TTL 过期 | corecore/src/ttl_cache.rs:166 | Instant::now() | ✅ 虚拟时钟 |
| T004 | Idempotency TTL 过期 | corecore/src/idempotency.rs:34 | monotonic_secs() | ✅ 虚拟时钟 |
| T005 | RateLimiter 窗口清理 | corecore/src/rate_limiter.rs:130 | monotonic_secs() | ✅ 虚拟时钟 |
| T006 | SlidingWindow 窗口过期 | corepkg/crosscutting/pillars/rate_limit.py:87 | Rust monotonic_secs() | ✅ 虚拟时钟 |
| T007 | ReconnectFSM 退避 sleep | corepkg/runtime/reconnect.py:138 | anyio.sleep | ✅ anyio 替换 |
| T008 | with_retry 退避 sleep | corepkg/runtime/resilience.py:382 | anyio.sleep | ✅ anyio 替换 |
| T009 | TickSource 每日触发 | adapters/scheduler/tick.py:162 | datetime.now(tz=UTC) | ❌ 不可注入 |
| T010 | IntervalSource 间隔触发 | adapters/scheduler/interval.py:194 | datetime.now(tz=UTC) | ❌ 不可注入 |
| T011 | Backoff 窗口重置 | watchdog/backoff.go:39 | time.Since | ❌ 不可注入 |
| T012 | Probe 探测间隔 | watchdog/runloop.go:43 | time.NewTicker | ❌ 不可注入 |
| T013 | 审计时间戳 | adapters/audit/file_sink.py:129 | datetime.now() | ❌ 不可注入 |
| T014 | Trace 时间戳 | corepkg/crosscutting/trace_store.py:247 | time.time() | ❌ 不可注入 |
| T015 | DispatchSession 过期检查 | adapters/crawlers/dispatch.py:61 | datetime.now() | ❌ 不可注入 |

---

## 6. 序列化面 (Serialization Surface)

| ID | 类型 | 文件 | 序列化方式 | 字段数 |
|----|------|------|-----------|--------|
| D001 | Envelope | corepkg/contracts/envelope.py:110 | msgspec.Struct | 18 |
| D002 | SendTextIntent | corepkg/contracts/intent/send.py:13 | msgspec.Struct | 6 |
| D003 | SendImageIntent | corepkg/contracts/intent/send.py:22 | msgspec.Struct | 4 |
| D004 | SendFileIntent | corepkg/contracts/intent/send.py:29 | msgspec.Struct | 4 |
| D005 | SendDingIntent | corepkg/contracts/intent/send.py:36 | msgspec.Struct | 7 |
| D006 | SendCardIntent | corepkg/contracts/intent/send.py:50 | msgspec.Struct | 10 |
| D007-D040 | 其余 28 种 Intent | corepkg/contracts/intent/*.py | msgspec.Struct | 2-8 |
| D041 | DispatchTrace | corepkg/crosscutting/trace_store.py:76 | msgspec.Struct | 10 |
| D042 | HandlerFailed | corepkg/runtime/events.py:22 | msgspec.Struct | 3 |
| D043 | IntentRaised | corepkg/runtime/events.py:30 | msgspec.Struct | 2 |
| D044 | AuditLogRaised | corepkg/runtime/events.py:38 | msgspec.Struct | 5 |
| D045 | MessageDelivered | corepkg/runtime/events.py:55 | msgspec.Struct | 7 |
| D046 | PeerHealthChanged | corepkg/runtime/events.py:87 | msgspec.Struct | 5 |
| D047 | PeerDied | corepkg/runtime/events.py:109 | msgspec.Struct | 4 |
| D048 | SemanticTopic | corepkg/contracts/semantic.py:22 | msgspec.Struct | 3 |
| D049 | AppYamlConfig | app/schemas.py:330 | Pydantic BaseModel | 7 |

---

## 7. 外部边界 (External Boundaries)

| ID | 边界 | 文件 | 协议 | mock 对象 |
|----|------|------|------|----------|
| X001 | 钉钉 OAuth2 Token | adapters/messaging/dingtalk_token.py:28 | HTTPS | alibabacloud SDK |
| X002 | 钉钉 Robot SDK | adapters/messaging/dingtalk_bot/_base.py:138 | HTTPS | RobotClient |
| X003 | 钉钉 Stream | adapters/messaging/dingtalk_stream.py:210 | TCP | DingTalkStreamClient |
| X004 | ERP WebSocket | adapters/messaging/erp_client.py:103 | WS | websockets.connect |
| X005 | MySQL | adapters/database/mysql_impl.py:39 | TCP | aiomysql |
| X006 | PostgreSQL | adapters/database/postgresql_impl.py:40 | TCP | asyncpg |
| X007 | DuckDB | adapters/storage/snapshots.py:58 | 本地文件 | duckdb |
| X008 | Playwright 浏览器 | adapters/crawlers/base/crawler.py:218 | 子进程 | playwright |
| X009 | HTTP 健康探测 | watchdog/probe.go:72 | HTTP | http.Client |
| X010 | 子进程管理 | watchdog/process_windows.go:21 | 系统调用 | os/exec |
| X011 | 子进程管理 | watchdog/process_linux.go:21 | 系统调用 | os/exec |
| X012 | OTLP 导出 | corepkg/crosscutting/pillars/otel_trace.py:118 | gRPC | OTLPSpanExporter |

---

## 8. 平台差异面 (Platform Differences)

| ID | 差异点 | Linux | Windows | 文件 |
|----|--------|-------|---------|------|
| P001 | 进程启动 | `exec.Command` | `cmd /c` | process_linux.go / process_windows.go |
| P002 | 优雅关闭 | SIGTERM → 进程组 | SIGINT → cmd.exe | process_linux.go:66 / process_windows.go:65 |
| P003 | 强制终止 | SIGKILL → 进程组 | Kill() → cmd.exe | process_linux.go:85 / process_windows.go:85 |
| P004 | 进程组 | Setpgid=true | HideWindow=true | process_linux.go:29 / process_windows.go:29 |
| P005 | 孤儿清理 | 进程组自动清理 | 需 Job Object | process_windows.go:91-96 |

---

## 9. 配置面 (Configuration Surface)

| ID | 配置项 | 文件 | 类型 | 默认值 | 校验规则 |
|----|--------|------|------|--------|---------|
| CFG001 | `app.peers` | app/schemas.py:341 | list[PeerSpec] | [] | discriminated union |
| CFG002 | `app.sources` | app/schemas.py:342 | list[SourceSpec] | [] | discriminated union |
| CFG003 | `app.handlers` | app/schemas.py:343 | list[str] | [] | module:object 格式 |
| CFG004 | `app.deps` | app/schemas.py:344 | list[DependencySpec] | [] | name 必填 |
| CFG005 | `app.pillars.topic_router.enabled` | app/schemas.py:198 | bool | True | - |
| CFG006 | `app.pillars.rate_limit.max_per_minute` | app/schemas.py:199 | int | 30 | - |
| CFG007 | `app.health_monitor.enabled` | app/schemas.py:223 | bool | False | - |
| CFG008 | `app.health_monitor.phi_threshold` | app/schemas.py:226 | float | 8.0 | - |
| CFG009 | `app.plugins` | app/schemas.py:347 | list[str] | [] | - |
| CFG010 | watchdog `probe.threshold` | watchdog/config.go:118 | int | 3 | > 0 |
| CFG011 | watchdog `backoff.initial` | watchdog/config.go:139 | duration | 1s | ≤ max |
| CFG012 | watchdog `restart_budget.max_restarts` | watchdog/config.go:119 | int | 3 | ≥ 0 |
| CFG013 | App `hop_limit` | app/_container.py:158 | int | 5 | - |

**Schema 策略**：所有 Pydantic schema 使用 `extra="forbid"`。

---

## 10. 错误分支 (Error Branches)

### 10.1 CircuitBreaker 构造校验

| ID | 错误场景 | 文件:行 |
|----|---------|---------|
| ER01 | name 为空 | corecore/src/circuit_breaker.rs:124 |
| ER02 | name 过长 (>256) | corecore/src/circuit_breaker.rs:127 |
| ER03 | failure_threshold = 0 | corecore/src/circuit_breaker.rs:133 |
| ER04 | success_threshold = 0 | corecore/src/circuit_breaker.rs:138 |
| ER05 | recovery_timeout 负 | corecore/src/circuit_breaker.rs:145 |
| ER06 | half_open_limit = 0 | corecore/src/circuit_breaker.rs:151 |

### 10.2 Idempotency 构造校验

| ID | 错误场景 | 文件:行 |
|----|---------|---------|
| ER07 | max_size = 0 | corecore/src/idempotency.rs:99 |

### 10.3 RateLimiter 构造校验

| ID | 错误场景 | 文件:行 |
|----|---------|---------|
| ER08 | max_per_window = 0 | corecore/src/rate_limiter.rs:42 |
| ER09 | max_per_window > 1000000 | corecore/src/rate_limiter.rs:46 |
| ER10 | window_seconds ≤ 0 | corecore/src/rate_limiter.rs:33 |

### 10.4 TokenBucket 构造校验

| ID | 错误场景 | 文件:行 |
|----|---------|---------|
| ER11 | rate ≤ 0 | corecore/src/token_bucket.rs:24 |
| ER12 | capacity = 0 | corecore/src/token_bucket.rs:33 |
| ER13 | capacity > 1000000 | corecore/src/token_bucket.rs:36 |

### 10.5 TtlCache 构造校验

| ID | 错误场景 | 文件:行 |
|----|---------|---------|
| ER14 | ttl ≤ 0 | corecore/src/ttl_cache.rs:128 |
| ER15 | max_size = 0 | corecore/src/ttl_cache.rs:132 |

### 10.6 事件管道错误

| ID | 错误场景 | 文件:行 |
|----|---------|---------|
| ER16 | hop_count 超限 | corepkg/runtime/matching.py:475 |
| ER17 | handler 异常 | corepkg/runtime/matching.py:640 |
| ER18 | dispatch 失败 | corepkg/runtime/sender.py:352 |
| ER19 | EventBus 未 start | corepkg/runtime/event.py:228 |
| ER20 | peer 未注册 | corepkg/runtime/peer.py:65 |
| ER21 | config 文件不存在 | app/config_loader.py:347 |
| ER22 | YAML 校验失败 | app/config_loader.py:419 |
| ER23 | 环境变量缺失 | app/config_loader.py:329 |
| ER24 | dep 重复注册 | app/_container.py:432 |
| ER25 | handler 依赖缺失 | app/_container.py:470 |
| ER26 | DingtalkToken 刷新失败 | adapters/messaging/dingtalk_token.py:72 |
| ER27 | BotInstance window 解析失败 | adapters/messaging/dingtalk_bot/_base.py:195 |
| ER28 | send_text 通道失败 | adapters/messaging/dingtalk_bot/_text.py:119 |
| ER29 | ErpInstance 未连接 | adapters/messaging/erp_ws.py:84 |
| ER30 | Saga step 失败 | corepkg/orchestration/saga.py:154 |
| ER31 | Saga 补偿失败 | corepkg/orchestration/saga.py:189 |
| ER32 | Trace 落盘失败 | corepkg/crosscutting/trace_store.py:316 |
| ER33 | 审计 sink 写入失败 | adapters/audit/file_sink.py:136 |
| ER34 | CircuitBreaker 打开拒绝 | corepkg/runtime/_orchestration.py:76 |
| ER35 | with_retry 耗尽 | corepkg/runtime/resilience.py:378 |
| ER36 | 幂等 claim 重复 | corepkg/runtime/idempotency.py:99 |

---

## 11. 完整性自检

| 指标 | 数值 |
|------|------|
| 公共入口 | 15 个 (E001-E007 + P001-P007 + G001-G003) |
| FFI 暴露面 | 14 个 Python 类/函数，约 85+ 个 `#[pymethod]` |
| 状态机 | 6 个 (CircuitBreaker, TokenBucket, Idempotency, Saga, ReconnectFSM, AppLifecycle) |
| 解析入口 | 10 个 (fuzz 分母) |
| 并发敏感点 | 12 个 |
| 时间依赖点 | 15 个 (7 可注入，8 不可注入) |
| 序列化面 | 49 个 msgspec.Struct/Pydantic 类型 |
| 外部边界 | 12 个 |
| 平台差异 | 5 个 |
| 配置项 | 13 个 |
| 错误分支 | 36 条 |
| Rust 测试 | **74** |
| Go 测试 | **17** |
| Python 测试 | **489** |