# 覆盖缺口报告 (Gap Report)

> 阶段2A产出物。行为面（行）× 参照场景维度（列）的覆盖矩阵与缺口分析。
> 每格分类：未覆盖 / 弱覆盖 / 误覆盖 / 冗余。

---

## 一、执行摘要

| 指标 | 数值 |
|------|------|
| 行为面条目总数 | ~90 |
| 现有测试函数总数 | 324（271 Python + 36 Rust + 17 Go） |
| **P0 缺口（数据正确性/Saga补偿/幂等/审计）** | 12 |
| **P1 缺口（错误路径/边界值/熔断限流重试/健康检查）** | 22 |
| **P2 缺口（其余）** | 8 |
| **弱覆盖需升级** | ~60 |
| **垃圾/冗余待删除** | ~15 |

---

## 二、P0 缺口（数据正确性 / Saga 补偿 / 幂等 fencing / 审计完整性）

### GAP-001: Saga 补偿逆序 & 部分补偿后再失败
- **缺失维度**：Temporal 补偿场景 2.2（中途失败逆序补偿、补偿自身失败重试）
- **行为面归属**：S001, S002, E030, E031
- **参照原型**：Temporal `verify(compensateHotel).cancel()` + `verify(compensateFlight, never()).cancel()`
- **当前状态**：`test_saga.py` 有 5 个测试，但缺少补偿逆序验证、补偿部分失败后再补偿的挂起态
- **补测方案**：新建 Saga 补偿逆序测试 + 补偿失败后补偿再失败测试

### GAP-002: Saga 崩溃恢复（中途崩溃后重放续跑）
- **缺失维度**：Event Sourcing 5.5（写一半崩溃一致性）、Temporal 2.3（确定性重放）
- **行为面归属**：P003, S001, S002
- **参照原型**：Temporal Crash 恢复重放、Event Sourcing WAL 恢复
- **当前状态**：无相关测试
- **补测方案**：模拟 Saga 执行到第 N 步崩溃 → 从持久化恢复 → 断言从断点继续

### GAP-003: 幂等 Generation Fence 完整场景
- **缺失维度**：幂等 9.3（旧代迟到写被拒）、9.4（崩溃后接管）
- **行为面归属**：S040, S041, E040, E041
- **参照原型**：new_ding Rust 测试 `complete_with_wrong_generation_is_rejected`、Kleppmann fencing token
- **当前状态**：Rust 层有 1 个 fence 测试，Python 层无；缺少 release→reclaim 新 gen 完整链路
- **补测方案**：新建 release→reclaim（新 gen）→complete（新 gen）→旧 gen 的 complete 无效

### GAP-004: 幂等并发竞态 claim（Python 层）
- **缺失维度**：幂等 9.1（并发同 key 恰好一个 claim 成功）
- **行为面归属**：C002, S040
- **参照原型**：new_ding Rust `concurrent_claim_single_winner`（16 线程）
- **当前状态**：Rust 层有并发测试，Python 层无
- **补测方案**：`asyncio.gather` 8 协程并发 `claim("contended")` → `assert(sum(claimed)==1)`

### GAP-005: 审计日志完整性（事件→审计记录→不可篡改）
- **缺失维度**：Event Sourcing 5.4（审计日志全量记录、不可篡改、时序因果）
- **行为面归属**：P002, B040-B042
- **参照原型**：Event Sourcing 哈希链验证、Merkle 树
- **当前状态**：`test_trace_audit.py` 有 10 个测试，但缺少审计日志不可篡改验证、时序因果 DAG 验证
- **补测方案**：N 个命令 → 断言审计记录 ≥ N；构造 `causationId` DAG 验证无环

### GAP-006: 事件流 append-only 不可变（TraceStore）
- **缺失维度**：Event Sourcing 5.1（事件一旦写入不可修改）
- **行为面归属**：P001
- **参照原型**：KurrentDB `ExpectedVersion` 乐观锁
- **当前状态**：无相关测试
- **补测方案**：写入 Trace → 按 trace_id 再次读取 → 断言字节完全一致

### GAP-007: Schema 校验 extra="forbid" 完整场景
- **缺失维度**：Pydantic 4.2（extra=forbid 五种路径）
- **行为面归属**：E050, 配置面 7.1
- **参照原型**：Pydantic `extra='forbid'` 逐字段测试
- **当前状态**：`test_yaml_load.py` 有 schema 测试，但缺少 extra="forbid" 专门用例
- **补测方案**：新建 `test_yaml_extra_forbid` 测试

### GAP-008: 配置环境变量缺失精确报错
- **缺失维度**：Pydantic 4.1（字段路径精确断言）
- **行为面归属**：E051
- **参照原型**：Pydantic `loc`+`type` 结构化断言
- **当前状态**：无相关测试
- **补测方案**：YAML 中引用 `${MISSING_ENV}` → 断言 ValueError 含字段路径

### GAP-009: Envelope 序列化往返无损（含所有字段类型）
- **缺失维度**：Event Sourcing 5.3（序列化往返无损）
- **行为面归属**：B010-B014（Envelope 构造）
- **参照原型**：属性化测试（Property-based）
- **当前状态**：`test_envelope.py` 有 31 个测试，但缺少属性化往返测试
- **补测方案**：随机生成 Envelope → `msgspec.to_builtins` → `msgspec.convert` → 断言与原对象一致

### GAP-010: Envelope 循环引用检测
- **缺失维度**：Event Sourcing 5.3（序列化鲁棒性）
- **行为面归属**：`app/_msgspec_serializer.py:69-111`
- **参照原型**：Event Sourcing 序列化递归深度保护
- **当前状态**：无相关测试
- **补测方案**：构造自引用对象 → 断言 `RecursionError`

### GAP-011: TraceStore 采样率边界
- **缺失维度**：Criterion 6.2（统计边界）
- **行为面归属**：P001, `corepkg/crosscutting/trace_store.py:182-229`
- **参照原型**：Criterion 噪声阈值
- **当前状态**：`test_trace_audit.py` 有测试，但缺少采样率精确边界（0.0/0.5/1.0）
- **补测方案**：`sample_rate=0.0` → 全部丢弃；`sample_rate=1.0` → 全部保留

### GAP-012: OTel Trace 采样丢弃 sentinel
- **缺失维度**：与 GAP-011 类似
- **行为面归属**：`corepkg/crosscutting/pillars/otel_trace.py:271-292`
- **当前状态**：无相关测试
- **补测方案**：`sample_rate=0.0` → begin() 返回 `_sampled_out_` 前缀 → record/end 无副作用

---

## 三、P1 缺口（错误路径 / 边界值 / 熔断限流重试 / 健康检查）

### GAP-020: 熔断器 HALF_OPEN 并发准入限制
- **缺失维度**：Resilience4j 3.1（半开态并发准入）
- **行为面归属**：S010, C003
- **参照原型**：Resilience4j `half_open_limit_caps_concurrent_probes`
- **当前状态**：Rust 有 `half_open_limit_caps_concurrent_probes` 测试，Python 层无
- **补测方案**：Python 层并发调用 `can_proceed()` → 断言恰好 `permitted` 个成功

### GAP-021: 熔断器 FORCED_OPEN/DISABLED 状态
- **缺失维度**：Resilience4j 3.1
- **行为面归属**：S011
- **当前状态**：无相关测试
- **补测方案**：`transitionToForcedOpenState()` → 断言永久拒绝；`transitionToDisabledState()` → 断言全部放行

### GAP-022: 限流器窗口边界（恰好用完/差一次）
- **缺失维度**：Resilience4j 3.2/3.3
- **行为面归属**：S030, S031
- **参照原型**：Resilience4j 边界值模式
- **当前状态**：Rust 有 `allows_within_limit` + `blocks_over_limit`，但缺少 exactly-N 和 exactly-(N-1) 的精确断言
- **补测方案**：`max_per_window=5` → 5 次通过 + 第 6 次拒绝

### GAP-023: 重试退避序列确定性断言
- **缺失维度**：Resilience4j 3.4（退避序列纯函数验证）
- **行为面归属**：S020, T005
- **参照原型**：Resilience4j `IntervalFunction` 纯函数调用
- **当前状态**：`test_resilience.py` 有 7 个测试，但退避序列未做确定性断言
- **补测方案**：`RetryConfig.calculate_delay(0)` → 断言 `base_delay * (1±jitter)` 范围内

### GAP-024: 重试 NonRetryableError 立即抛出
- **缺失维度**：Resilience4j 3.4（不重试的异常）
- **行为面归属**：E022, `corepkg/runtime/resilience.py:370-373`
- **当前状态**：无相关测试
- **补测方案**：`with_retry(fn_that_raises_NonRetryableError)` → 断言仅调用 1 次

### GAP-025: 健康检查 liveness/readiness 分层
- **缺失维度**：K8s Probe 5.1（依赖故障→ready红live绿；进程故障→live红）
- **行为面归属**：B001-B003, S060
- **参照原型**：K8s `runReadinessFailTest` + `RunLivenessTest`
- **当前状态**：`test_health.py` 有 13 个测试，但缺少 liveness/readiness 语义分离测试
- **补测方案**：依赖未就绪时 → GET /health/ready 返回非200 但 GET /health/live 返回200

### GAP-026: Phi Accrual 死亡判定边界
- **缺失维度**：Resilience4j 3.2（边界值）
- **行为面归属**：S060, S061
- **参照原型**：Resilience4j 阈值恰好/差一次
- **当前状态**：`test_health.py` 有测试，但缺少 φ 恰好超过阈值 vs 差一点
- **补测方案**：固定心跳间隔 → 时间推进到 φ 恰好 > threshold → 断言 is_dead

### GAP-027: 健康检查 PeerDied 事件发布
- **缺失维度**：K8s Probe 5.1
- **行为面归属**：E060, B041
- **当前状态**：`test_health.py` 有测试，但缺少 PeerDied 完整事件链验证
- **补测方案**：模拟 φ > threshold → 断言 `PeerDied` 事件发布 + restart_command 执行

### GAP-028: 爬虫 RateLimiter 与 Retry
- **缺失维度**：Resilience4j 3.3 + Playwright 7.1
- **行为面归属**：B050-B052, X008
- **当前状态**：无相关测试
- **补测方案**：爬虫触发限流 → 断言退避等待；目标站点超时 → 断言重试

### GAP-029: 爬虫目标站点病态响应
- **缺失维度**：Playwright 7.1（畸形 body、编码错误、重定向循环）
- **行为面归属**：B050-B052
- **当前状态**：无相关测试
- **补测方案**：mock 目标站点返回畸形 HTML → 断言爬虫优雅降级

### GAP-030: WebSocket 重连 FSM 完整状态转移
- **缺失维度**：Camel 1.2（路由边界替换）
- **行为面归属**：S050
- **当前状态**：无相关测试
- **补测方案**：CONNECTING → 失败 → BACKOFF → CONNECTING → CONNECTED → 断开 → BACKOFF → STOPPED

### GAP-031: Handler 依赖注入缺失报错
- **缺失维度**：Spring Test 10.2（DI 最小替换）
- **行为面归属**：E013
- **当前状态**：`test_adapters.py` 有测试，但缺少 `HandlerDependencyError` 精确断言
- **补测方案**：注册 handler 声明 `dep_missing` → 断言 `HandlerDependencyError`

### GAP-032: Handler 签名校验错误
- **缺失维度**：Pydantic 4.1（结构化错误断言）
- **行为面归属**：`corepkg/runtime/handler.py:81-121`
- **当前状态**：无相关测试
- **补测方案**：`@handler` 装饰器传入非法签名 → 断言 `HandlerSignatureError` 精确 code

### GAP-033: EventBus 订阅者异常隔离
- **缺失维度**：Event Sourcing 5.5（部分失败不传播）
- **行为面归属**：C001, `corepkg/runtime/event.py:233-249`
- **当前状态**：`test_event_bus.py` 有 22 个测试，但缺少"一个订阅者抛异常不影响其他订阅者"
- **补测方案**：注册 2 个订阅者，第 1 个抛异常 → 断言第 2 个仍被调用

### GAP-034: CommandBus 未注册命令返回空
- **缺失维度**：Temporal 2.5（Activity mock 策略）
- **行为面归属**：`corepkg/contracts/commands.py:98-134`
- **当前状态**：无相关测试
- **补测方案**：`dispatch(UnknownCommand)` → 断言返回 `[]`

### GAP-035: CommandBus 重复订阅拒绝
- **缺失维度**：幂等 9.1（防止重复注册）
- **行为面归属**：`corepkg/contracts/commands.py:67-85`
- **当前状态**：无相关测试
- **补测方案**：两次 `subscribe(CancelOrder, handler)` → 断言第二次抛 ValueError

### GAP-036: Plugin 信任模型（trusted/not-trusted）
- **缺失维度**：Spring Test 10.1（最小替换信任边界）
- **行为面归属**：`corepkg/crosscutting/plugin.py:87-153`
- **当前状态**：无相关测试
- **补测方案**：trusted=true → entry 执行；trusted=false → entry 跳过

### GAP-037: TopicRouter 未知 topic 返回空列表
- **缺失维度**：Camel 1.1（内联 Mock）
- **行为面归属**：`corepkg/crosscutting/pillars/topic_router.py:31-52`
- **当前状态**：无相关测试
- **补测方案**：`resolve(unknown_topic)` → 返回 `[]`（短路 dispatch）

### GAP-038: RegexClassifier 阈值边界
- **缺失维度**：Resilience4j 3.2（边界值）
- **行为面归属**：`corepkg/crosscutting/router.py:46-90`
- **当前状态**：无相关测试
- **补测方案**：关键词命中 → confidence=1.0 ≥ threshold=0.7 → 通过；threshold=1.0 → 不通过

### GAP-039: 配置文件不存在报错
- **缺失维度**：Pydantic 4.1（字段路径精确断言）
- **行为面归属**：E002
- **当前状态**：`test_yaml_load.py` 有测试，缺少精确断言
- **补测方案**：`load_app_from_yaml("nonexistent.yaml")` → `FileNotFoundError`

### GAP-040: 环境变量缺失报错含字段路径
- **缺失维度**：Pydantic 4.1
- **行为面归属**：E051
- **当前状态**：无相关测试
- **补测方案**：YAML 含 `${MISSING_ENV}` → 断言错误消息含字段路径

### GAP-041: App stop 后 _emit 丢弃事件
- **缺失维度**：Event Sourcing 5.5（崩溃一致性）
- **行为面归属**：S070, `app/_container.py:994-1009`
- **当前状态**：无相关测试
- **补测方案**：App.stop() → `_emit(event)` → 断言事件被丢弃（不抛异常）

---

## 四、P2 缺口

### GAP-050: 爬虫 PagePool 并发限制
- **行为面归属**：`adapters/crawlers/base/page_pool.py`
- **当前状态**：无相关测试

### GAP-051: 数据库连接池健康检查
- **行为面归属**：X006, X007
- **当前状态**：无相关测试

### GAP-052: DuckDB SagaStore 并发写入
- **行为面归属**：P003, C007
- **当前状态**：无相关测试

### GAP-053: Scheduler 每日重置
- **行为面归属**：B013, T007
- **当前状态**：无相关测试

### GAP-054: 爬虫 BrowserInstance 生命周期
- **行为面归属**：`adapters/crawlers/base/browser_instance.py`
- **当前状态**：无相关测试

### GAP-055: 日志分类路由（dispatch/handler/saga/sender）
- **行为面归属**：P006, `corepkg/runtime/logging.py:112-156`
- **当前状态**：无相关测试

### GAP-056: 日志级别环境变量覆盖
- **行为面归属**：`corepkg/runtime/logging.py:59-106`
- **当前状态**：无相关测试

### GAP-057: TraceStore 错误必留（always_keep_errors）
- **行为面归属**：P001, `corepkg/crosscutting/trace_store.py:182-198`
- **当前状态**：`test_trace_audit.py` 有测试，但缺少精确验证

---

## 五、弱覆盖清单（需升级，非缺口）

| 文件 | 问题 | 升级方向 |
|------|------|----------|
| `test_saga.py` | 仅 5 个测试，缺补偿逆序、补偿失败、崩溃恢复 | 补暗路径变体 |
| `test_idempotency.py` | 21 个测试但缺并发竞态、TTL 边界 | 补并发 + TTL 边界 |
| `test_resilience.py` | 7 个测试但缺半开并发、退避序列 | 补边界 + 序列断言 |
| `test_health.py` | 13 个测试但缺 liveness/readiness 分层 | 补语义分离 |
| `test_event_bus.py` | 22 个测试但缺订阅者异常隔离 | 补故障注入 |
| `test_sender.py` | 仅 2 个测试 | 补完整发送路径 |
| `test_dark_scenarios.py` | 12 个测试但缺系统性暗路径 | 补枚举 |
| `test_adapters.py` | 7 个测试 | 补边界条件 |

---

## 六、按优先级排序

### P0 — 立即补（数据正确性 / Saga 补偿 / 幂等 / 审计）
1. GAP-001: Saga 补偿逆序 + 补偿失败
2. GAP-002: Saga 崩溃恢复
3. GAP-003: 幂等 Generation Fence 完整链路
4. GAP-004: 幂等并发竞态 claim（Python 层）
5. GAP-005: 审计日志完整性
6. GAP-006: 事件流 append-only 不可变
7. GAP-007: Schema extra="forbid" 完整场景
8. GAP-008: 配置环境变量缺失精确报错
9. GAP-009: Envelope 序列化往返无损
10. GAP-010: Envelope 循环引用检测
11. GAP-011: TraceStore 采样率边界
12. GAP-012: OTel Trace 采样丢弃 sentinel

### P1 — 高优先级（错误路径 / 边界 / 熔断限流重试 / 健康检查）
13-33: GAP-020 至 GAP-041（21 个）

### P2 — 中优先级（其余）
34-41: GAP-050 至 GAP-057（8 个）