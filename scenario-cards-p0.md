# 场景卡集 (Scenario Cards)

> 阶段3产出物。新建与重写测试的准入条件。每张卡含正向证据、排除证据、Given/When/Then、暗路径变体、时间依赖声明。

---

## SC-001: Saga 补偿逆序验证

**来源**：GAP-001, execution-plan P0-01/P0-02

**正向证据**：
- `corepkg/orchestration/saga.py:114-139` — `Saga.run()` 顺序执行 step，失败触发 `_compensate()`
- `corepkg/orchestration/compensation.py:14-27` — `compensation_order()` 返回已完成 step 的**逆序**列表
- `corepkg/orchestration/saga.py:173-216` — `_compensate()` 对 `compensation_order` 结果逐个调用 `step.compensate()`

**排除证据**：
- 这不是"正向步骤全部成功"场景（那是 SC-001b）
- 这不是"补偿自身失败"场景（那是 SC-001c）
- 证据：`_compensate()` 只在 `_failed_in(steps)` 为 True 时调用（`saga.py:129`），与正向全部成功互斥

**Given**：
- 3 个 Step（step_a, step_b, step_c），每个有 `run()` 和 `compensate()`
- step_a 和 step_b 的 `run()` 成功，step_c 的 `run()` 抛出异常
- 使用 `InMemorySagaStore`（真实持久化，非 mock）

**When**：
- `saga.run(env)` 执行

**Then**：
- Saga 状态为 `COMPENSATED`
- `step_c.compensate()` **不被调用**（失败的 step 不补偿）
- `step_b.compensate()` 被调用 **1 次**，且参数为 `step_b.run()` 的返回值
- `step_a.compensate()` 被调用 **1 次**，且参数为 `step_a.run()` 的返回值
- `step_b.compensate()` 在 `step_a.compensate()` **之前**被调用（逆序）
- SagaStore 中 step 状态：step_a=COMPENSATED, step_b=COMPENSATED, step_c=FAILED

**暗路径变体**：
- [x] 错误路径：第 3 步失败 → 逆序补偿 2 步 ✅（本卡）
- [ ] 错误路径：第 1 步失败 → 无补偿（0 个已完成 step）
- [ ] 错误路径：补偿第 2 步时失败 → 第 1 步仍被补偿，Saga 状态为 COMPENSATE_FAILED
- [ ] 边界值：恰好 1 个 step → 失败后无补偿
- [ ] 边界值：恰好 2 个 step → 第 2 步失败 → 补偿第 1 步

**时间依赖声明**：无。Saga 编排不涉及真实时间。

---

## SC-002: Saga 崩溃恢复（中途崩溃后重放续跑）

**来源**：GAP-002, execution-plan P0-03

**正向证据**：
- `corepkg/orchestration/saga.py:226-278` — `_persist()` 在每步执行后持久化 Saga 状态
- `corepkg/orchestration/saga.py:114-139` — `Saga.run()` 从 `self.workflow.steps` 读取当前快照
- `adapters/workflows/duckdb_store.py` — `DuckDbSagaStore` 支持 `put()`/`get()` 持久化

**排除证据**：
- 这不是"从零开始执行 Saga"场景
- 证据：崩溃恢复需要 SagaStore 中有已持久化的中间状态，通过 `store.get(saga_id)` 恢复

**Given**：
- 3 个 Step，使用 `DuckDbSagaStore` 真实持久化
- step_a 执行成功并持久化，step_b 执行成功并持久化
- 在 step_c 执行前模拟崩溃（Saga 对象被销毁）
- 从 SagaStore 读取 `saga_id` 的持久化状态，重建 Saga 实例

**When**：
- 重建的 Saga 继续执行 `run(env)`

**Then**：
- step_a 和 step_b **不**被重新执行（从持久化状态恢复）
- step_c 被正常执行
- Saga 最终状态为 `DONE`
- `SagaCompleted` 事件被发布

**暗路径变体**：
- [x] 崩溃点：正向步骤中途崩溃 → 恢复续跑 ✅（本卡）
- [ ] 崩溃点：补偿中途崩溃 → 恢复后从断点继续补偿
- [ ] 边界值：崩溃前恰好持久化了 0 个 step → 从头开始
- [ ] 边界值：崩溃前恰好持久化了全部 step → 恢复后直接完成

**时间依赖声明**：无。

---

## SC-003: 幂等 Generation Fence 完整链路

**来源**：GAP-003, execution-plan P0-04

**正向证据**：
- `corecore/src/idempotency.rs:194-206` — `complete_inner()` 检查 `generation` 匹配
- `corecore/src/idempotency.rs:208-216` — `release_inner()` 检查 `generation` 匹配
- `corepkg/runtime/idempotency.py:89-105` — Python 层 `complete()` 使用 `pop` 取出 generation

**排除证据**：
- 这不是"首次 claim 成功"场景
- 证据：fence 场景需要先 release 再 reclaim，generation 会递增，旧 gen 的 complete 必须被拒绝

**Given**：
- `InMemoryIdempotencyCache` 实例
- 线程 A `claim("k")` 成功，获得 `gen=1`
- 线程 A `release("k", gen=1)` 成功
- 线程 B `claim("k")` 成功，获得 `gen=2`

**When**：
- 线程 A 用旧 `gen=1` 调用 `complete("k", gen=1)`

**Then**：
- `complete("k", gen=1)` 返回 `False`（generation 不匹配）
- 线程 B 用 `gen=2` 调用 `complete("k", gen=2)` 返回 `True`
- 再次 `claim("k")` 返回 `was_completed=True`

**暗路径变体**：
- [x] 错误路径：旧 gen 的 complete 被拒 ✅（本卡）
- [ ] 错误路径：旧 gen 的 release 被静默忽略
- [ ] 错误路径：release 后的 reclaim 获得新 gen
- [ ] 并发：8 协程并发 release + reclaim → 恰好一个 winner

**时间依赖声明**：无。TTL 不参与此场景。

---

## SC-004: 幂等并发竞态 claim（Python 层）

**来源**：GAP-004, execution-plan P0-05

**正向证据**：
- `corecore/src/idempotency.rs:158-186` — `claim_inner()` 使用 `entry()` API 原子操作
- `corepkg/runtime/idempotency.py:89-105` — `InMemoryIdempotencyCache.claim()` 调用 Rust `_store.claim(key)`

**排除证据**：
- 这不是 Rust 层的并发测试（Rust 已有 `concurrent_claim_single_winner`）
- 证据：Python 层通过 `asyncio.gather` 并发调用，验证 Python 包装层不引入 TOCTOU

**Given**：
- `InMemoryIdempotencyCache` 实例
- 8 个协程

**When**：
- 8 个协程通过 `asyncio.gather` 并发调用 `cache.claim("contended")`

**Then**：
- 恰好 1 个协程返回 `True`
- 其余 7 个协程返回 `False`
- 获胜者的 `generation` 非零

**暗路径变体**：
- [x] 并发：同 key 竞态 claim ✅（本卡）
- [ ] 并发：不同 key 并发 claim → 全部成功
- [ ] 边界值：并发度 2 → 恰好 1 个 winner
- [ ] 边界值：并发度 16 → 恰好 1 个 winner

**时间依赖声明**：无。

---

## SC-005: 审计日志完整性

**来源**：GAP-005, execution-plan P0-06

**正向证据**：
- `adapters/audit/file_sink.py:114-145` — `on_audit()` 把事件追加到当天 JSONL 文件
- `adapters/audit/file_sink.py:55-64` — `_path_for()` 按日期生成文件路径
- `corepkg/runtime/events.py:38-53` — `AuditLogRaised` 事件结构

**排除证据**：
- 这不是"审计日志写入成功"的 happy path
- 证据：完整性验证需要崩溃后检查文件内容，确保所有已确认事件都在文件中

**Given**：
- `AuditFileSink` 实例，`dir=tmp_path`
- `EventBus` 已订阅 `AuditLogRaised` 事件
- 发布 N=10 个 `AuditLogRaised` 事件

**When**：
- 等待所有事件处理完成
- 读取当天 JSONL 文件

**Then**：
- 文件存在
- 文件行数 = 10
- 每行可解析为 JSON，含 `action`/`payload`/`env_id`/`trace_id`/`ts` 字段
- 所有 `env_id` 与发布的事件一一对应

**暗路径变体**：
- [x] 正确路径：N 个事件 → 文件 N 行 ✅（本卡）
- [ ] 错误路径：写入中途崩溃 → 文件行数 ≤ N（at-least-once 语义）
- [ ] 边界值：0 个事件 → 文件不存在
- [ ] 边界值：日期切换 → 新文件

**时间依赖声明**：涉及 `event.timestamp` 和 `datetime.now()`。测试中通过 `conftest.py` 的 `_control_nondeterminism` fixture 固定 `time.time()`。

---

## SC-006: TraceStore append-only 不可变

**来源**：GAP-006, execution-plan P0-07

**正向证据**：
- `corepkg/crosscutting/trace_store.py:231-248` — `begin()` 创建 `DispatchTrace`
- `corepkg/crosscutting/trace_store.py:271-295` — `end()` 计算 duration 并落盘
- `corepkg/crosscutting/trace_store.py:76-99` — `DispatchTrace` 是 `frozen=True` msgspec.Struct

**排除证据**：
- 这不是"TraceStore 正常写入"场景
- 证据：不可变验证需要写入后再次读取，比对字节级一致性

**Given**：
- `TraceStore` 实例，`root=tmp_path`
- 创建 Envelope(trace_id="trace-001", text="hello")

**When**：
- `tid = trace.begin(env)` → `trace.record(tid, kind="match", spec="re")` → `trace.end(tid)`
- 读取落盘文件内容

**Then**：
- 文件存在：`{tmp_path}/{YYYY-MM-DD}/trace-001.{env_id}.json`
- 文件内容可解析为 JSON
- `trace_id` 字段 = "trace-001"
- `text` 字段 = "hello"
- `duration_ms` ≥ 0
- 重复读取同一文件得到相同内容

**暗路径变体**：
- [x] 正确路径：写入后读取 → 内容一致 ✅（本卡）
- [ ] 错误路径：写入中途崩溃 → 文件不存在或为空
- [ ] 边界值：空 text → 正常落盘

**时间依赖声明**：涉及 `time.time()` 和 `received_at`。通过 `conftest.py` fixture 固定。

---

## SC-007: Schema extra="forbid" 完整场景

**来源**：GAP-007, execution-plan P0-08

**正向证据**：
- `app/schemas.py:19` — `BotPeerSpec.model_config = ConfigDict(extra="forbid")`
- `app/schemas.py:65` — `ErpPeerSpec.model_config = ConfigDict(extra="forbid")`
- 所有 Pydantic model 均 `extra="forbid"`

**排除证据**：
- 这不是"字段缺失报错"场景
- 证据：`extra="forbid"` 触发 `extra_forbidden` 错误类型，`missing` 是 `missing` 类型，二者互斥

**Given**：
- 包含额外字段的 YAML 配置文本（如 `peers[0].unknown_field: "value"`）

**When**：
- `load_app_from_yaml(path)` 或直接 `RootConfig.model_validate(raw)`

**Then**：
- 抛出 `ValidationError`
- 错误列表中包含 `type: 'extra_forbidden'`
- 错误 `loc` 指向额外字段路径

**暗路径变体**：
- [x] 错误路径：Model 级别 forbid ✅（本卡）
- [ ] 错误路径：运行时 `model_validate(..., extra='forbid')` 覆盖
- [ ] 错误路径：JSON 字符串中的额外字段
- [ ] 边界值：0 个额外字段 → 正常通过
- [ ] 边界值：多个额外字段 → 各自独立错误

**时间依赖声明**：无。

---

## SC-008: 配置环境变量缺失精确报错

**来源**：GAP-008, execution-plan P0-09

**正向证据**：
- `app/config_loader.py:304-333` — `_expand_env()` 递归展开 `${ENV_VAR}`，缺失时抛出 `ValueError` 含字段路径
- `app/config_loader.py:326-330` — 错误消息格式：`配置字段 {field_path} 引用了缺失的环境变量 {name}`

**排除证据**：
- 这不是"环境变量存在且正常展开"场景
- 证据：缺失环境变量触发 `ValueError`，存在环境变量正常替换

**Given**：
- YAML 配置文件含 `${MISSING_ENV_VAR_12345}`
- 环境变量 `MISSING_ENV_VAR_12345` 未设置

**When**：
- `load_yaml_text(path)` 被调用

**Then**：
- 抛出 `ValueError`
- 错误消息包含字段路径（如 `peers.0.app_key`）
- 错误消息包含缺失的环境变量名

**暗路径变体**：
- [x] 错误路径：环境变量缺失 ✅（本卡）
- [ ] 错误路径：嵌套字段中的环境变量缺失
- [ ] 错误路径：列表元素中的环境变量缺失
- [ ] 边界值：空环境变量名 `${}` → 行为？

**时间依赖声明**：无。

---

## SC-009: Envelope 序列化往返无损

**来源**：GAP-009, execution-plan P0-10

**正向证据**：
- `corepkg/contracts/envelope.py:110-201` — `Envelope` 是 `msgspec.Struct(frozen=True, kw_only=True)`
- `app/_msgspec_serializer.py:26-37` — `_dump()` 使用 `msgspec.to_builtins`

**排除证据**：
- 这不是"Envelope 字段默认值"场景
- 证据：往返测试需要构造完整 Envelope → 序列化 → 反序列化 → 比对原始对象

**Given**：
- 完整构造的 Envelope（含所有字段：id/type/source/msg_kind/text/content/raw/source_msg_id/conversation_id/sender_id/sender_name/reply_to/trace_id/upstream_trace_id/hop_count/received_at/meta）

**When**：
- `msgspec.to_builtins(env)` 序列化
- `msgspec.convert(builtins, Envelope)` 反序列化

**Then**：
- 反序列化后的 Envelope 与原 Envelope 逐字段相等
- `env.id` 不变
- `env.source.kind` 和 `env.source.name` 不变
- `env.text` 不变
- `env.reply_to.kind`/`name`/`window` 不变

**暗路径变体**：
- [x] 正确路径：全字段往返 ✅（本卡）
- [ ] 边界值：空 Envelope（仅默认值）→ 往返
- [ ] 边界值：Unicode 文本 → 往返
- [ ] 边界值：最大长度字段 → 往返

**时间依赖声明**：涉及 `received_at` 字段（`time.time()`）。通过 `conftest.py` fixture 固定。

---

## SC-010: Envelope 循环引用检测

**来源**：GAP-010, execution-plan P0-11

**正向证据**：
- `app/_msgspec_serializer.py:69-111` — `EncHook.__call__()` 维护 `_seen_ids` 集合检测循环引用
- `app/_msgspec_serializer.py:90-95` — 检测到循环引用抛出 `RecursionError`

**排除证据**：
- 这不是"正常序列化"场景
- 证据：循环引用检测通过 `id(obj)` 追踪已访问对象，只在对象重复出现时触发

**Given**：
- 构造一个自引用结构（如 `content` 字段指向 Envelope 自身）

**When**：
- `_dump(intents)` 被调用

**Then**：
- 抛出 `RecursionError`
- 错误消息包含"检测到循环引用"

**暗路径变体**：
- [x] 错误路径：自引用对象 → RecursionError ✅（本卡）
- [ ] 边界值：深度嵌套但无循环 → 正常序列化
- [ ] 边界值：嵌套深度恰好达到 `_MAX_SERIALIZATION_DEPTH` → RecursionError

**时间依赖声明**：无。

---

## SC-011: TraceStore 采样率边界

**来源**：GAP-011, execution-plan P0-12

**正向证据**：
- `corepkg/crosscutting/trace_store.py:128-135` — `TraceStore.__init__()` 接受 `sample_rate` 参数
- `corepkg/crosscutting/trace_store.py:182-229` — `_should_persist()` 实现采样逻辑

**排除证据**：
- 这不是"全采样正常落盘"场景
- 证据：`sample_rate=0.0` 时全部丢弃，`sample_rate=1.0` 时全部保留

**Given**：
- `TraceStore` 实例，`sample_rate=0.0`
- 创建 N=10 个 Envelope

**When**：
- 对每个 Envelope 执行 `begin` → `record` → `end`

**Then**：
- 无文件落盘（`_should_persist` 全部返回 False）
- `trace_store.sampling_stats["dropped"]` ≥ 10

**暗路径变体**：
- [x] 边界值：`sample_rate=0.0` → 全部丢弃 ✅（本卡）
- [ ] 边界值：`sample_rate=1.0` → 全部保留
- [ ] 边界值：`sample_rate=0.5` → 近似一半保留
- [ ] 错误路径：`always_keep_errors=True` → 有错误的 trace 即使采样丢弃也保留

**时间依赖声明**：涉及 `time.time()`。通过 `conftest.py` fixture 固定。

---

## SC-012: OTel Trace 采样丢弃 sentinel

**来源**：GAP-012, execution-plan P0-13

**正向证据**：
- `corepkg/crosscutting/pillars/otel_trace.py:271-292` — `begin()` 对采样丢弃返回 `_sampled_out_` 前缀
- `corepkg/crosscutting/pillars/otel_trace.py:319-341` — `record()`/`end()` 对 sentinel 前缀短路

**排除证据**：
- 这不是"OTel 正常 trace"场景
- 证据：sentinel 字符串 `_sampled_out_` 是专门标记，让 `record`/`end` 短路

**Given**：
- `OTelTracePillar` 实例，`sample_rate=0.0`
- 创建 Envelope

**When**：
- `tid = trace.begin(env)` 返回 `"_sampled_out_xxxxx"`
- `trace.record(tid, kind="match", spec="test")` 调用
- `trace.end(tid)` 调用

**Then**：
- `tid` 以 `"_sampled_out_"` 开头
- `record` 调用不触发 span event（短路）
- `end` 调用不触发 span.end()（短路）
- 无异常抛出

**暗路径变体**：
- [x] 错误路径：采样丢弃 → sentinel 短路 ✅（本卡）
- [ ] 边界值：`sample_rate=0.0` → 全部返回 sentinel
- [ ] 边界值：`sample_rate=1.0` → 全部正常 trace

**时间依赖声明**：涉及 OTel span 内部时钟。无需注入（测试仅验证 sentinel 短路逻辑）。