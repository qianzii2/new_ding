# 统一执行计划 (Execution Plan)

> 阶段 2C 交付物。合并 gap-report.md 和 test-audit.md。

## 执行优先级

### 第 0 批：毒化项清理
无。Rust/Go 无现有测试，不存在非确定性污染。

### 第 1 批：P0 缺口 — Rust 核心模块测试 (新建)

| 编号 | 模块 | 场景 | 参照 | 类型 |
|------|------|------|------|------|
| E-R01 | CircuitBreaker | 状态机完整流转 + 时间窗口到期 | tokio pause | 新建 Rust #[tokio::test] |
| E-R02 | CircuitBreaker | FFI 构造校验 + can_proceed 返回值契约 | pydantic-core | 新建 Python pytest |
| E-R03 | SlidingWindowRateLimiter | check() 窗口边界 + 并发 | tokio pause | 新建 Rust #[tokio::test] |
| E-R04 | TokenBucket | 补充/消耗数学 + retry_after 计算 | tokio pause | 新建 Rust #[tokio::test] |
| E-R05 | IdempotencyStore | 并发 claim 竞态 + generation fencing | loom | 新建 Rust #[test] |
| E-R06 | IdempotencyStore | TTL 过期 + 批量 API | 标准 | 新建 Rust #[test] |
| E-R07 | TraceWriter | 序列化 roundtrip + flush 节流 | serde | 新建 Rust #[test] |
| E-R08 | TtlCache | 容量驱逐 + TTL 过期 | 标准 | 新建 Rust #[test] |

### 第 2 批：P0 缺口 — Go watchdog 测试 (新建)

| 编号 | 模块 | 场景 | 参照 | 类型 |
|------|------|------|------|------|
| E-G01 | probe | 错误分类 table-driven | K8s pkg/probe | 新建 Go test |
| E-G02 | backoff | 退避曲线逐点验证 | go-retryablehttp | 新建 Go test |
| E-G03 | process | 信号序列真子进程 | etcd pkg/expect | 新建 Go test |
| E-G04 | config | 字段校验 | 标准 | 新建 Go test |
| E-G05 | runloop | 混合 mock+真子进程 | 标准 | 新建 Go test |

### 第 3 批：P1 缺口 (新建)

| 编号 | 模块 | 场景 |
|------|------|------|
| E-H01 | HandlerMatcher | 数据驱动 fixture 匹配语义 |
| E-H02 | Python FFI | 每个 #[pyfunction] 异常路径 |
| E-H03 | 健康检查 | 分层语义 (ready vs live) |

### 第 4 批：删除 (25 条)

常量测试、getter 测试、类型继承测试 → 直接删除。每条在 test-audit.md 中标记。

### 第 5 批：重写 (50 条)

时间依赖测试：`asyncio.sleep(0.01)` → `tokio::time::pause()` 或 mock clock
TTL 测试：`ttl_s=0` hack → 虚拟时钟快进

### 第 6 批：升级 (60 条)

RateLimiter 测试：补充 `check()` 调用测试
TokenBucket 测试：补充 `check()` 调用测试
批量 API 测试：补充 `claim_batch` 等

### 第 7 批：合并 (20 条)

test_idempotency.py 与 test_idempotency_fence.py 重复项合并

### 第 8 批：基建收尾

抽取公共 fixture/builder，规范化测试目录结构