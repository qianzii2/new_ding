# 行为面测绘 (Behavior Surface)

> 阶段1产出物。仅基于生产代码（禁止阅读测试代码），枚举全部可测行为。
> 每个条目带 `file:line` 证据，注明意图、输入、输出/状态变化、错误模式、并发与时间注记。

---

## 一、公共入口

### 1.1 HTTP 健康检查端点

| ID | 入口 | 证据 | 意图 | 输入 | 输出 | 错误模式 |
|----|------|------|------|------|------|----------|
| B001 | `GET /health` | `corepkg/runtime/health_monitor.py:528-535` | 进程存活检查 | HTTP GET | 200 `{"status":"ok"}` | 端口未绑定 → 连接拒绝 |
| B002 | `GET /health/live` | `corepkg/runtime/health_monitor.py:490-495` | 轻量存活探测 | HTTP GET | 200 `{"status":"alive"}` + `lifecycle` | 进程内部故障 → 非200 |
| B003 | `GET /health/ready` | `corepkg/runtime/health_monitor.py:496-522` | 依赖就绪检查 | HTTP GET | 200 `{"status":"ready"}` + `peers` 状态 | 依赖不可用 → 503 |
| B004 | `GET /_monitoring/events` | `corepkg/runtime/health_monitor.py:540-560` | SSE 事件流 | HTTP GET | SSE 流（`data: {"type":"PeerDied",...}`） | 连接断开 → 客户端重连 |

### 1.2 消息消费入口

| ID | 入口 | 证据 | 意图 | 输入 | 输出 |
|----|------|------|------|------|------|
| B010 | DingTalk Stream 消息 | `adapters/messaging/dingtalk_stream.py:34-284` | 钉钉群聊/私聊消息 | 钉钉回调 JSON | Envelope(type="dingtalk.message") |
| B011 | ERP WebSocket Client | `adapters/messaging/erp_client.py:61-149` | 主动连接 ERP 收消息 | WebSocket 文本帧 | Envelope(type=erp.*) |
| B012 | ERP WebSocket Server | `adapters/messaging/erp_server.py:27-145` | 被动接收 ERP 连接 | WebSocket 客户端消息 | Envelope(type=erp.*) |
| B013 | Tick 定时触发 | `adapters/scheduler/tick.py:47-283` | 本地 HH:MM 定时 | TickSpec | Envelope(type=tick.env_type) |
| B014 | Interval 定时触发 | `adapters/scheduler/interval.py:68-387` | 固定间隔 | IntervalTriggerSpec | Envelope(type=spec.env_type) |

### 1.3 App 调度入口

| ID | 入口 | 证据 | 意图 |
|----|------|------|------|
| B020 | `App.run()` | `app/_container.py:427-450` | 启动全部 Source → 事件循环 |
| B021 | `App._dispatch_one(env)` | `app/_container.py:452-510` | 单条 Envelope 完整调度 |
| B022 | `App._dispatch_with_trace(env, tid)` | `app/_container.py:512-570` | 带 trace 的调度 |
| B023 | `App.from_yaml(path)` | `app/_container.py:1012-1022` | YAML 配置加载 |

### 1.4 Saga/Workflow 启动入口

| ID | 入口 | 证据 | 意图 |
|----|------|------|------|
| B030 | `Workflow.run(env, saga_runner)` | `corepkg/orchestration/workflow.py:40-53` | 启动 Saga 工作流 |
| B031 | `Saga.run(env)` | `corepkg/orchestration/saga.py:114-139` | 顺序执行 Step + 补偿 |
| B032 | `WorkflowPillar.dispatch_workflow(env, name)` | `corepkg/crosscutting/pillar.py:159-168` | Container 级工作流调度 |

### 1.5 事件订阅入口

| ID | 入口 | 证据 | 意图 |
|----|------|------|------|
| B040 | `EventBus.subscribe(event_type, handler)` | `corepkg/runtime/event.py:149-173` | 注册事件订阅 |
| B041 | `EventBus.publish(event)` | `corepkg/runtime/event.py:200-212` | 同步发布事件 |
| B042 | `EventBus.dispatch(event)` | `corepkg/runtime/event.py:214-230` | fire-and-forget |

### 1.6 爬虫触发入口

| ID | 入口 | 证据 | 意图 |
|----|------|------|------|
| B050 | `BaseCrawler.run()` | `adapters/crawlers/base/crawler.py` | 爬虫主循环 |
| B051 | `DispatchCrawler.fetch_daily_touch()` | `adapters/crawlers/dispatch.py` | 拉取每日触达数据 |
| B052 | `ReportDownloader.download()` | `adapters/crawlers/reports.py` | 下载报表 |

---

## 二、状态机

### 2.1 Saga 状态机

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S001 | SagaStatus | `corepkg/orchestration/saga.py:61-68` | RUNNING → DONE（全部成功） / FAILED（Step 失败） / COMPENSATED（补偿成功） / COMPENSATE_FAILED（补偿失败） |
| S002 | StepStatus | `corepkg/orchestration/step.py:28-44` | PENDING → RUNNING → DONE / FAILED → COMPENSATING → COMPENSATED / COMPENSATE_FAILED |

### 2.2 熔断器状态机

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S010 | CircuitState | `corecore/src/circuit_breaker.rs:21-26` | CLOSED → OPEN（失败达阈值） / HALF_OPEN（等待到期） → CLOSED（探测成功） / OPEN（探测失败） |
| S011 | FORCED_OPEN / DISABLED | `corecore/src/circuit_breaker.rs` | 手动强制状态，不自动转移 |

### 2.3 重试退避状态

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S020 | RetryConfig | `corepkg/runtime/resilience.py:291-318` | 每次 attempt 指数退避：`base_delay * backoff_factor^attempt` + jitter |

### 2.4 限流窗口

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S030 | SlidingWindowRateLimiter | `corecore/src/rate_limiter.rs:160-195` | 窗口内时间戳计数，过期自动淘汰 |
| S031 | TokenBucketRateLimiter | `corecore/src/token_bucket.rs:93-131` | 按速率补充 token，消耗到 0 则拒绝 |

### 2.5 幂等 Claim 生命周期

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S040 | ClaimState | `corecore/src/idempotency.rs:12-16` | Processing → Completed（complete 成功）/ Released（release 删除） |
| S041 | Generation Fence | `corecore/src/idempotency.rs:194-206` | `complete(key, gen)` 仅当 gen==当前 generation 时成功 |

### 2.6 重连状态机

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S050 | ReconnectState | `corepkg/runtime/reconnect.py:33-38` | CONNECTING → CONNECTED → BACKOFF → CONNECTING → STOPPED |

### 2.7 健康监控状态

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S060 | HealthStatus | `corepkg/runtime/health_status.py:22-35` | ALIVE → SUSPICIOUS（φ升高） → DEAD（φ>阈值） → UNKNOWN |
| S061 | PhiAccrualMonitor | `corepkg/runtime/health_monitor.py:122-248` | 心跳间隔历史 → 计算 φ 值 → 判断死亡 |

### 2.8 App 生命周期

| ID | 状态机 | 证据 | 状态转移 |
|----|--------|------|----------|
| S070 | AppLifecycle | `app/_container.py:161-168` | STARTING → READY → STOPPING → STOPPED |

---

## 三、持久化点与审计日志

| ID | 持久化点 | 证据 | 存储方式 | 格式 |
|----|----------|------|----------|------|
| P001 | Trace 落盘 | `corepkg/crosscutting/trace_store.py:297-337` | JSONL 文件 + Rust TraceWriter | `{tid, eid, data}` |
| P002 | AuditLog 落盘 | `adapters/audit/file_sink.py:114-145` | JSONL 文件 | `{action, payload, env_id, trace_id, ts}` |
| P003 | Saga 持久化 | `corepkg/orchestration/saga.py:226-278` | SagaStore（DuckDB/Memory） | `{name, status, error}` |
| P004 | Idempotency 存储 | `corecore/src/idempotency.rs:82-94` | DashMap 内存 | `{state, timestamp, generation}` |
| P005 | Scheduler 持久化 | `adapters/scheduler/persistence.py` | JSON 文件 | `{state, triggers, last_fired}` |
| P006 | 日志文件 | `corepkg/runtime/logging.py:265-328` | RotatingFileHandler | app.log / dispatch.log / handler.log / saga.log / sender.log / error.log |
| P007 | 配置加载 | `app/config_loader.py:336-403` | YAML 文件 | Pydantic 校验后装配 |

---

## 四、错误分支（逐条编号）

### 4.1 App 启动错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E001 | ConfigLoadError | `app/errors.py:25-64` | YAML 校验失败 | 打印字段路径 + 退出 |
| E002 | FileNotFoundError | `main.py:47-49` | 配置文件不存在 | sys.exit(2) |
| E003 | corecore 未编译 | `corepkg/_accel/_singletons.py:38-42` | `import corecore` 失败 | RuntimeError |

### 4.2 Envelope 调度错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E010 | hop_limit 超限 | `corepkg/runtime/matching.py:370-377` | `env.hop_count >= HOP_LIMIT` | 丢弃消息 |
| E011 | Guard 拒绝 | `app/_container.py:838-848` | GuardPillar.check() 返回 False | 记录日志，跳过 |
| E012 | Handler 异常 | `corepkg/runtime/matching.py:640-649` | handler 执行抛异常 | 发布 HandlerFailed 事件 |
| E013 | 依赖注入缺失 | `corepkg/runtime/handler.py:123-136` | handler 声明了未注册的 dep | HandlerDependencyError |

### 4.3 Intent 发送错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E020 | CircuitOpenError | `corepkg/runtime/resilience.py:245-259` | 熔断器打开 | 拒绝发送 |
| E021 | IntentExecutionError | `corepkg/runtime/sender.py:73-75` | 单条 Intent 执行失败 | 进入重试器 |
| E022 | MaxRetriesExceeded | `corepkg/runtime/resilience.py:360-381` | 重试全部失败 | 最终 DeliveryResult(success=False) |
| E023 | NotSupportedForErpError | `corepkg/runtime/sender.py:69-70` | Erp 目标上调用 at/is_at_all | TypeError |
| E024 | Peer 未注册 | `corepkg/runtime/peer.py:48-68` | `peers.get(name)` 失败 | KeyError |

### 4.4 Saga 编排错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E030 | Step 执行失败 | `corepkg/orchestration/saga.py:152-166` | `step.run(env)` 抛异常 | 标记 FAILED → 触发补偿 |
| E031 | 补偿执行失败 | `corepkg/orchestration/saga.py:173-216` | `step.compensate(env, result)` 抛异常 | 标记 COMPENSATE_FAILED → 继续下一个 |
| E032 | Saga 持久化失败 | `corepkg/orchestration/saga.py:226-278` | store.put 异常 | 分级日志（开发错误/运行时错误） |

### 4.5 幂等错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E040 | Claim 已存在 | `corecore/src/idempotency.rs:158-186` | 同一 key 重复 claim | 返回 `already_processing=true` |
| E041 | 旧 generation 被拒 | `corecore/src/idempotency.rs:194-206` | complete/release 使用旧 gen | 返回 false 或静默忽略 |
| E042 | TTL 过期 | `corecore/src/idempotency.rs:34-38` | 条目超过 TTL | 惰性清理 |

### 4.6 配置校验错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E050 | ValidationError | `app/schemas.py` Pydantic | 字段缺失/类型错误/extra 字段 | 逐字段路径 + 错误类型 |
| E051 | 环境变量缺失 | `app/config_loader.py:304-333` | `${ENV_NAME}` 未设置 | ValueError 含字段路径 |

### 4.7 健康检查错误

| ID | 错误 | 证据 | 触发条件 | 处理 |
|----|------|------|----------|------|
| E060 | PeerDied 事件 | `corepkg/runtime/health_monitor.py:868-907` | φ > threshold | 发布 PeerDied + 执行重启命令 |
| E061 | 重启命令失败 | `corepkg/runtime/health_monitor.py:942-962` | 重启进程返回非0 | 记录 error 日志 |

---

## 五、并发点

| ID | 并发点 | 证据 | 并发类型 | 风险 |
|----|--------|------|----------|------|
| C001 | EventBus.dispatch | `corepkg/runtime/event.py:214-230` | 后台 task group 派发 | 订阅者并发执行 |
| C002 | Idempotency claim | `corecore/src/idempotency.rs:158-186` | DashMap shard 锁 | TOCTOU（已用 entry API 修复） |
| C003 | CircuitBreaker 状态 | `corecore/src/circuit_breaker.rs:84-91` | `Arc<Mutex<Inner>>` | 状态读写原子性 |
| C004 | RateLimiter buckets | `corecore/src/rate_limiter.rs:160-195` | `Arc<Mutex<AHashMap>>` | 窗口计数原子性 |
| C005 | HandlerGroup dispatch | `corepkg/runtime/matching.py:414-438` | `anyio.create_task_group` | 非阻塞 handler 并发 |
| C006 | PeerRegistry 注册 | `corepkg/runtime/peer.py:34-46` | 单线程（App 启动期） | 无并发风险 |
| C007 | Saga 补偿 | `corepkg/orchestration/saga.py:173-216` | 顺序补偿（非并发） | 补偿自身失败时的重试 |

---

## 六、时间依赖点

| ID | 时间依赖 | 证据 | 时钟可注入？ | 当前控制方式 |
|----|----------|------|-------------|-------------|
| T001 | CircuitBreaker 恢复超时 | `corecore/src/circuit_breaker.rs:176-178` | ✅ 可注入 | `recovery_timeout_secs` 参数 |
| T002 | RateLimiter 窗口 | `corecore/src/rate_limiter.rs:129-148` | ❌ 不可注入 | `monotonic_secs()` 单调时钟 |
| T003 | TokenBucket 补充速率 | `corecore/src/token_bucket.rs:115-130` | ❌ 不可注入 | `monotonic_secs()` 单调时钟 |
| T004 | Idempotency TTL | `corecore/src/idempotency.rs:34-38` | ❌ 不可注入 | `monotonic_secs()` 单调时钟 |
| T005 | Retry 退避延迟 | `corepkg/runtime/resilience.py:301-318` | ❌ 不可注入 | `anyio.sleep(delay)` |
| T006 | ReconnectFSM 退避 | `corepkg/runtime/reconnect.py:116-138` | ❌ 不可注入 | `anyio.sleep(sleep_for)` |
| T007 | TickSource 定时 | `adapters/scheduler/tick.py:156-173` | ❌ 不可注入 | `datetime.now()` + `anyio.sleep` |
| T008 | IntervalSource 间隔 | `adapters/scheduler/interval.py:186-219` | ❌ 不可注入 | `datetime.now()` + `anyio.sleep` |
| T009 | 健康检查间隔 | `corepkg/runtime/health_monitor.py:728-770` | ❌ 不可注入 | `asyncio.sleep(check_interval)` |
| T010 | Trace 时间戳 | `corepkg/crosscutting/trace_store.py:247` | ❌ 不可注入 | `time.time()` |
| T011 | AuditLog 时间戳 | `adapters/audit/file_sink.py:129` | ❌ 不可注入 | `datetime.now().timestamp()` |
| T012 | Envelope.received_at | `corepkg/contracts/envelope.py:153` | ❌ 不可注入 | `time.time()` |

> **待改造清单**：T002-T012 均不可注入虚拟时钟。阶段3场景卡中，涉及这些时间依赖的测试必须显式声明"使用真实时钟 + 参数调节"或"需要改造为可注入时钟"。

---

## 七、配置面

### 7.1 Schema 字段清单

| 字段路径 | 类型 | 默认值 | 校验规则 | 证据 |
|----------|------|--------|----------|------|
| `app.peers[].kind` | `Literal["bot","erp"]` | 必填 | discriminated union | `app/schemas.py:72-75` |
| `app.peers[].name` | `str` | 必填 | — | `app/schemas.py:21` |
| `app.sources[].kind` | `Literal["dingtalk","erp_server","erp_client","tick"]` | 必填 | discriminated union | `app/schemas.py:147-150` |
| `app.handlers[]` | `list[str]` | `[]` | module:object 格式 | `app/schemas.py:343` |
| `app.deps[].name` | `str` | 必填 | — | `app/schemas.py:160` |
| `app.deps[].value` | `Any` | `None` | 与 factory 二选一 | `app/schemas.py:161` |
| `app.deps[].factory` | `str` | `None` | 含 `.` 的完整路径 | `app/schemas.py:162` |
| `app.pillars.topic_router.enabled` | `bool` | `True` | — | `app/schemas.py:172` |
| `app.pillars.rate_limit.max_per_minute` | `int` | `30` | — | `app/schemas.py:179` |
| `app.health_monitor.enabled` | `bool` | `False` | — | `app/schemas.py:223` |
| `app.health_monitor.phi_threshold` | `float` | `8.0` | — | `app/schemas.py:226` |
| `app.health_monitor.check_interval` | `float` | `5.0` | — | `app/schemas.py:227` |
| `app.health_monitor.peers[].name` | `str` | 必填 | — | `app/schemas.py:213` |
| `app.health_monitor.peers[].host` | `str` | 必填 | — | `app/schemas.py:214` |
| `app.health_monitor.peers[].health_port` | `int` | `8080` | — | `app/schemas.py:215` |
| `app.health_monitor.peers[].restart_command` | `str` | `""` | — | `app/schemas.py:216` |

**extra 策略**：所有 Pydantic model 均 `ConfigDict(extra="forbid")`。

### 7.2 环境变量

| 变量 | 意图 | 默认值 | 证据 |
|------|------|--------|------|
| `APP_LOG_CONSOLE_LEVEL` | 控制台日志级别 | `INFO` | `corepkg/runtime/logging.py:65` |
| `APP_LOG_FILE_LEVEL` | 文件日志级别 | `DEBUG` | `corepkg/runtime/logging.py:66` |
| `APP_LOG_LEVEL` | 同时覆盖两者 | 无 | `corepkg/runtime/logging.py:69` |
| `APP_LOG_LEVEL_<MODULE>` | 模块级覆盖 | 无 | `corepkg/runtime/logging.py:84-87` |
| `${ENV_VAR}` | YAML 中引用环境变量 | 必填 | `app/config_loader.py:304-333` |
| `OTEL_CONSOLE_EXPORTER` | 启用 OTel 控制台导出 | 无 | `corepkg/crosscutting/pillars/otel_trace.py:123` |

---

## 八、外部边界

| ID | 边界 | 证据 | 出站/入站 | 协议 | 被熔断/重试包装？ |
|----|------|------|-----------|------|-------------------|
| X001 | 钉钉 Stream API | `adapters/messaging/dingtalk_stream.py:207-243` | 入站 | WebSocket | ❌ 入站 |
| X002 | 钉钉 Robot SDK | `adapters/messaging/dingtalk_bot/_base.py:137-138` | 出站 | HTTPS | ✅ CircuitBreaker + Retry |
| X003 | 钉钉 OAuth2 Token | `adapters/messaging/dingtalk_token.py:28-82` | 出站 | HTTPS | ❌ 内置重试 3 次 |
| X004 | ERP WebSocket | `adapters/messaging/erp_client.py:61-149` | 双向 | WebSocket | ❌ ReconnectFSM |
| X005 | ERP WebSocket Server | `adapters/messaging/erp_server.py:27-145` | 入站 | WebSocket | ❌ 入站 |
| X006 | MySQL 数据库 | `adapters/database/mysql_impl.py:39-419` | 出站 | TCP | ❌ 连接池 |
| X007 | PostgreSQL 数据库 | `adapters/database/postgresql_impl.py:40-320` | 出站 | TCP | ❌ 连接池 |
| X008 | 爬虫目标站点 | `adapters/crawlers/base/crawler.py` | 出站 | HTTPS | ✅ RateLimiter + Retry |
| X009 | OTLP Trace 导出 | `corepkg/crosscutting/pillars/otel_trace.py:117-118` | 出站 | gRPC | ❌ |

---

## 完整性自检

| 检查项 | 数值 |
|--------|------|
| 错误分支总数 | 20 |
| 公共入口数 | 10 |
| 状态机数 | 8 |
| 持久化点数 | 7 |
| 并发点数 | 7 |
| 时间依赖点数 | 12（其中可注入 1，不可注入 11） |
| 配置字段数 | 16 |
| 外部边界数 | 9 |
| **行为条目总数** | **~90** |