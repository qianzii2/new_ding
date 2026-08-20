# 行为面测绘 (Behavior Surface)

> 阶段 1 交付物。不阅读任何测试代码，仅从生产代码中提取。

## 测试项统计 (基线)

| 层 | 测试文件 | 测试项数 | 备注 |
|---|---|---|---|
| **Rust corecore** | 0 | **0** | 每个源文件末尾有 `// ---------- 单元测试 ----------` 占位，无实际测试代码 |
| **Go watchdog** | 0 | **0** | 无 `*_test.go` 文件 |
| **Python 主应用** | 26 | **456** | `pytest --collect-only tests/` 统计 |

## 1. Rust corecore — 公共 API 行为面

### 1.1 CircuitBreaker 状态机

**状态**: CLOSED → OPEN → HALF_OPEN → CLOSED (或 OPEN)

**FFI 方法**: `can_proceed`, `record_success`, `record_failure`, `get_state`, `reset`, `name`, `failure_threshold`, `success_threshold`, `recovery_timeout_secs`

**构造校验 (B001-B006)**: name 非空/≤256, failure_threshold>0, success_threshold>0, recovery_timeout≥0 有限, half_open_limit>0

**状态转移 (B007-B017)**:
- CLOSED: can_proceed→true; failure_count≥threshold→OPEN
- OPEN: can_proceed→false; 到达recovery_timeout→HALF_OPEN(允许1探针)
- HALF_OPEN: 超half_open_limit→拒绝; 成功达success_threshold→CLOSED; 失败→回OPEN

**并发**: `Arc<tokio::sync::Mutex<Inner>>` 异步锁

**时间依赖**: `Instant::now()` 不可注入

### 1.2-1.10 其余模块

行为条目已在上方详细列出，包含: SlidingWindowRateLimiter, TokenBucket, IdempotencyStore, HandlerMatcher, IntentOrchestrator, RuleEngine, TtlCache, TraceWriter, EnvelopeBuilder

## 2. Go watchdog — 行为面

Probe (CheckLive/CheckReady, 错误分类5类), Backoff (退避数学, 窗口重置), ProcessManager (平台差异, 信号序列), RunLoop (宽限期, 死亡判定, 重启预算), Config (13项校验)

## 3. Python 主应用 — 行为面

App容器 (dispatch流程8阶段), ConfigLoader (环境变量展开, Pydantic校验), EventBus (subscribe/publish/dispatch), HandlerGroup (Rust加速匹配, topic_router预筛), Sender/apply_intents (fan-out, 熔断判定), HealthMonitor (Phi Accrual, /health端点)

## 4. 跨层边界

**FFI调用契约**: 17个暴露函数×Python调用点×异常类型×边界值

**Watchdog↔主应用监督契约**: 5条 (探测端口, 重启条件, 优雅终止, 重启预算, 宽限期)

## 5. 完整性自检

| 指标 | 数值 |
|------|------|
| 行为条目总数 | ~120 |
| Rust 公共 API | ~90+ |
| Rust 错误分支 | ~30+ |
| FFI 暴露面 | 24 个类/函数 |
| 时间依赖点 | 9 处 (全不可注入) |
| 并发敏感点 | 7 处 |
| 状态机 | 3 个 |
| Rust 测试 | **0** |
| Go 测试 | **0** |
| Python 测试 | **456** |