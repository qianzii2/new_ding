# 覆盖缺口报告 (Gap Report)

> 阶段 2A 交付物。行为面 × 参照场景维度 → 缺口分类与优先级。

## 缺口总览

| 层 | 测试现状 | P0 缺口 | P1 缺口 | P2 缺口 |
|---|---|---|---|---|
| **Rust corecore** | 0 测试 | 全部 | 全部 | 全部 |
| **Go watchdog** | 0 测试 | 全部 | 全部 | 全部 |
| **Python 主应用** | 456 测试 | 待审计 | 待审计 | 待审计 |

## P0 缺口 (数据正确性 / FFI 边界 / 状态机 / 并发)

### R-P0-01: CircuitBreaker 状态机无测试
- **缺失**: CLOSED→OPEN→HALF_OPEN→CLOSED 全部状态转移 + 半开并发准入 + 窗口到期
- **参照**: tokio `time_pause.rs` 确定性状态转移测试
- **补测**: `#[tokio::test(start_paused = true)]` 逐状态转移 + `time::advance()` 验证窗口到期

### R-P0-02: CircuitBreaker FFI 边界无测试
- **缺失**: 构造校验 (name空/过长/threshold=0)、can_proceed 返回值 (bool, str)、record_success/failure 效果
- **参照**: pydantic-core 每个 `#[pymethod]` 至少一条 Python 测试
- **补测**: `tests/unit/corecore/test_circuit_breaker.py` 逐方法测试

### R-P0-03: SlidingWindowRateLimiter 数学无测试
- **缺失**: 窗口过期清理、恰好满窗口 vs 差一次、并发 check、容量上限 65536
- **参照**: tokio pause + 确定性时间推进
- **补测**: Rust 侧 `#[tokio::test]` 验证窗口边界行为

### R-P0-04: TokenBucket 补充数学无测试
- **缺失**: token 补充速率、消耗扣减、retry_after 计算、容量上限
- **参照**: tokio pause 逐点验证
- **补测**: Rust 侧 `#[tokio::test]` 验证 token 补充公式

### R-P0-05: IdempotencyStore 并发竞态无测试
- **缺失**: 并发同 key claim 只允许一个执行者、generation fencing (迟到 complete 被拒绝)、TTL 过期回收
- **参照**: loom 穷举交错 (tokio loom 模式)
- **补测**: loom CD 检查 + `#[tokio::test]` 并发 claim 测试

### R-P0-06: TraceWriter 追加完整性无测试
- **缺失**: 追加有序、flush 节流、write 一半崩溃后一致性、JSON 序列化 roundtrip
- **参照**: serde roundtrip 6 步验证
- **补测**: `encode_intents` → `decode` 逐字段断言 + flush 节流验证

### G-P0-01: watchdog 进程管理语义无测试
- **缺失**: SIGTERM→宽限→SIGKILL 序列、拒不退出→KILL、僵尸回收、Windows/Linux 差异
- **参照**: etcd `pkg/expect` 真子进程
- **补测**: `process_test.go` 用 `exec.Command("sleep", "30")` 等假进程

### G-P0-02: watchdog backoff 曲线无测试
- **缺失**: 初始→倍增→上限→窗口重置逐点断言
- **参照**: go-retryablehttp 时钟注入逐点验证
- **补测**: `backoff_test.go` 注入 `timeNow` 变量

### G-P0-03: watchdog probe 错误分类无测试
- **缺失**: 超时/拒连/5xx/4xx/畸形 body/慢响应/重定向 逐类用例
- **参照**: K8s pkg/probe table-driven 30+ case
- **补测**: `probe_test.go` 用 `httptest.NewServer` 注入各类错误

## P1 缺口

### R-P1-01: HandlerMatcher 匹配语义
- **缺失**: 空模式/重叠模式/Unicode/非UTF-8输入/大小写/锚定/优先级/DNF语义
- **参照**: regex 数据驱动 fixture (25+ TOML 文件)
- **补测**: fixture 文件 + `include_str!` 逐条断言

### R-P1-02: TtlCache 容量驱逐与过期
- **缺失**: 恰好到期、容量满驱逐、LRU 顺序、并发读写
- **参照**: 标准 LRU 测试模式
- **补测**: `#[test]` 验证驱逐策略

### P-P1-01: Python 侧 FFI 异常传播
- **缺失**: 每个 `#[pyfunction]` 的异常类型和边界值测试
- **参照**: pydantic-core `tests/test_errors.py`
- **补测**: 对每个 FFI 函数添加异常路径测试

### G-P1-01: watchdog config 校验
- **缺失**: 13 项校验规则的非法输入分支
- **参照**: 标准 table-driven 校验测试
- **补测**: `config_test.go` 逐字段校验

### P-P1-02: 健康检查分层
- **缺失**: 依赖故障→ready红live绿 / 进程内部故障→live红 / 恢复后回绿
- **补测**: HTTP 集成测试

## P2 缺口

- 跨平台差异 (Windows/Linux 信号差异)
- asyncio 取消与异常传播
- 边界值通则 (0/1/最大/空/UTF-8边界)

## 执行优先级

1. **毒化项**: 无 (Rust/Go 无现有测试，不存在非确定性污染)
2. **P0 缺口**: R-P0-01~06, G-P0-01~03
3. **P1 缺口**: R-P1-01~02, P-P1-01~02, G-P1-01
4. **P2 缺口**: 边界值 + 跨平台