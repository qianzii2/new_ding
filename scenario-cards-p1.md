# 场景卡集 — P1（错误路径 / 边界值 / 熔断限流重试 / 健康检查）

> 阶段3产出物。P1 优先级场景卡。

---

## SC-020: 熔断器 HALF_OPEN 并发准入限制

**来源**：GAP-020, execution-plan P1-01

**正向证据**：
- `corecore/src/circuit_breaker.rs:185-195` — `can_proceed()` 在 HalfOpen 状态下检查 `half_open_probes >= half_open_limit`
- `corecore/src/circuit_breaker.rs:96-99` — `half_open_limit` 默认 1

**排除证据**：这不是"CLOSED→OPEN→HALF_OPEN→CLOSED 完整转移"场景（那是 Rust 层已有测试覆盖的）

**Given**：`CircuitBreaker(half_open_limit=3)`，已处于 HALF_OPEN 状态

**When**：并发调用 `can_proceed()` 4 次

**Then**：恰好 3 次返回 `True`，第 4 次返回 `False`（`TOO_MANY_PROBES`）

**暗路径**：[x] 并发准入限制 ✅ / [ ] half_open_limit=1 ✅ / [ ] 探测成功后恢复到 CLOSED

**时间依赖**：使用 `recovery_timeout_secs=0.0` 立即进入 HALF_OPEN，无需真实时间。

---

## SC-021: 熔断器 FORCED_OPEN/DISABLED 状态

**来源**：GAP-021, execution-plan P1-02

**正向证据**：
- `corecore/src/circuit_breaker.rs` — `transitionToForcedOpenState()` / `transitionToDisabledState()` 手动强制状态
- `corepkg/runtime/resilience.py:41-99` — Python 包装层

**Given**：`CircuitBreaker(name="test")`

**When**：`transitionToForcedOpenState()` 后调用 `can_proceed()`；`transitionToDisabledState()` 后调用 `can_proceed()`

**Then**：FORCED_OPEN → `can_proceed()` 返回 `False`；DISABLED → `can_proceed()` 返回 `True`

**暗路径**：[x] FORCED_OPEN 永久拒绝 / [x] DISABLED 全部放行 / [ ] FORCED_OPEN 推进时间后仍为 FORCED_OPEN

**时间依赖**：无。

---

## SC-022: 限流器窗口边界（恰好 vs 差一次）

**来源**：GAP-022, execution-plan P1-03

**正向证据**：
- `corecore/src/rate_limiter.rs:129-148` — `check_and_record()` 在 `timestamps.len() >= max_size` 时拒绝
- `corepkg/crosscutting/pillars/rate_limit.py:76-106` — Python 包装层 `check()`

**Given**：`SlidingWindowRateLimiter(max_per_window=5, window_seconds=60.0)`

**When**：同一 source 连续调用 `check()` 5 次，然后第 6 次

**Then**：前 5 次全部 `allowed=true`，第 6 次 `allowed=false` + `reason="rate_limit"`

**暗路径**：[x] 恰好达到阈值 → 拒绝 / [ ] 差一次（4 次）→ 仍允许 / [ ] 不同 source 独立计数

**时间依赖**：使用 `monotonic_secs()` 单调时钟，窗口内不依赖真实时间流逝。

---

## SC-023: 重试退避序列确定性断言

**来源**：GAP-023, execution-plan P1-04

**正向证据**：
- `corepkg/runtime/resilience.py:291-318` — `RetryConfig.calculate_delay(attempt)` 计算退避延迟
- `corepkg/runtime/resilience.py:301-318` — 公式：`base_delay * backoff_factor^attempt + jitter`

**Given**：`RetryConfig(base_delay=1.0, backoff_factor=2.0, max_delay=30.0, jitter=0.0)`

**When**：调用 `calculate_delay(0)`, `calculate_delay(1)`, `calculate_delay(2)`

**Then**：`calculate_delay(0) ≈ 1.0`（±jitter），`calculate_delay(1) ≈ 2.0`，`calculate_delay(2) ≈ 4.0`

**暗路径**：[x] 退避序列确定性 / [ ] jitter=0.3 时值在范围内 / [ ] max_delay 截断

**时间依赖**：无。`calculate_delay` 是纯函数。

---

## SC-024: 重试 NonRetryableError 立即抛出

**来源**：GAP-024, execution-plan P1-05

**正向证据**：
- `corepkg/runtime/resilience.py:267-274` — `NonRetryableError` 异常类
- `corepkg/runtime/resilience.py:370-373` — `with_retry()` 中 `except NonRetryableError: raise`

**Given**：`RetryConfig(max_attempts=5)`，一个协程在第 1 次调用时抛出 `NonRetryableError`

**When**：`await with_retry(fn_that_raises, config=RetryConfig(max_attempts=5))`

**Then**：`NonRetryableError` 立即被 re-raise，不进入任何重试，函数仅被调用 1 次

**暗路径**：[x] NonRetryableError 立即抛出 / [ ] 普通 Exception 正常重试

**时间依赖**：无（立即抛出，不 sleep）。

---

## SC-025: 健康检查 liveness/readiness 分层

**来源**：GAP-025, execution-plan P1-06

**正向证据**：
- `corepkg/runtime/health_monitor.py:490-495` — `/health/live` 端点
- `corepkg/runtime/health_monitor.py:496-522` — `/health/ready` 端点
- `corepkg/runtime/health_monitor.py:528-535` — `/health` 端点

**Given**：`HealthMonitor` 实例，依赖未就绪（对端不可达）

**When**：`GET /health/live` 和 `GET /health/ready`

**Then**：`/health/live` 返回 200（进程存活，即使依赖故障）；`/health/ready` 返回 503（依赖未就绪）

**排除证据**：这不是"进程内部故障导致 liveness 红"场景——进程内部故障（如 OOM）会触发 liveness 失败，与依赖故障的触发条件互斥。

**暗路径**：[x] 依赖故障→ready 红 live 绿 / [ ] 所有依赖就绪→ready 绿 live 绿 / [ ] 进程故障→live 红

**时间依赖**：无（健康检查是同步端点）。

---

## SC-033: EventBus 订阅者异常隔离

**来源**：GAP-033, execution-plan P1-09

**正向证据**：
- `corepkg/runtime/event.py:233-249` — `_safe()` 用 try/except 包裹每个 handler，单个崩溃不影响其他

**Given**：`EventBus` 实例，注册 2 个订阅者：sub_1 抛异常，sub_2 正常

**When**：`await bus.publish(event)`

**Then**：sub_2 仍被调用（sub_1 的异常不传播），事件被正常发布

**暗路径**：[x] 一个订阅者失败不影响其他 / [ ] 所有订阅者都失败 → 事件仍发布完成

**时间依赖**：无。

---

## SC-034: CommandBus 未注册命令返回空

**来源**：GAP-034, execution-plan P1-10

**正向证据**：
- `corepkg/contracts/commands.py:98-134` — `dispatch()` 中 `handler = self._handlers.get(type(cmd))`，未注册返回 `[]`

**Given**：`CommandBus` 实例，未注册任何 handler

**When**：`await bus.dispatch(CancelOrder(order_id="123"))`

**Then**：返回 `[]`（空列表），不抛异常

**暗路径**：[x] 未注册命令返回空 / [ ] 已注册命令正常分派

**时间依赖**：无。

---

## SC-035: CommandBus 重复订阅拒绝

**来源**：GAP-035, execution-plan P1-11

**正向证据**：
- `corepkg/contracts/commands.py:67-85` — `subscribe()` 检查 `cmd_type in self._handlers`，重复时抛 `ValueError`

**Given**：`CommandBus` 实例

**When**：两次调用 `bus.subscribe(CancelOrder, handler)`

**Then**：第二次抛出 `ValueError("CommandBus 重复订阅")`

**暗路径**：[x] 重复订阅拒绝 / [ ] 不同命令类型独立订阅

**时间依赖**：无。

---

## SC-041: App stop 后 _emit 丢弃事件

**来源**：GAP-041, execution-plan P1-12

**正向证据**：
- `app/_container.py:994-1009` — `_emit()` 检查 `self._stopped`，已停止时跳过

**Given**：`App` 实例已 `stop()` 完成

**When**：调用 `app._emit(event)`

**Then**：事件被丢弃（不抛异常），`bus.dispatch` 不被调用

**暗路径**：[x] stop 后丢弃事件 / [ ] 未 stop 时正常派发

**时间依赖**：无。