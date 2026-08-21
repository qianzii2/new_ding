# 已知限制 (Known Limitations)

> 质量检查体系当前无法完成的检查项，含原因和后续路径。

## 1. 确定性仿真（手段 3）

| 项目 | 说明 |
|------|------|
| 状态 | 未落地 |
| 原因 | `corecore/Cargo.toml` 中 tokio `time` feature 故意不启用，全部时间逻辑走 `std::time::Instant`。虚拟时钟 (`start_paused` + `time::advance`) 需 `time` feature |
| 影响 | 6 个 Rust 时间依赖点（CircuitBreaker recovery_timeout、TokenBucket 补充、TtlCache TTL、Idempotency TTL、RateLimiter 窗口、SlidingWindow 窗口）全部使用 `recovery_timeout=0` / `ttl=0` hack 替代真实虚拟时钟 |
| 后续 | 评估启用 `time` feature 对现有 `std::time::Instant` 行为的兼容性影响，在 Cargo.toml 添加 `time` feature 后引入 `#[tokio::test(start_paused = true)]` 测试 |

## 2. 模糊测试（手段 5）

| 项目 | 说明 |
|------|------|
| 状态 | 未落地 |
| 原因 | `cargo-fuzz` 需要 nightly Rust 工具链，当前项目使用 stable Rust |
| 影响 | 10 个解析入口（envelope_builder JSON、rule_engine regex、app/schemas YAML、msgspec.json.decode 等）无 fuzz 覆盖 |
| 后续 | 安装 nightly 工具链 (`rustup install nightly`)，为 `envelope_builder` 和 `rule_engine` 创建 `cargo-fuzz` 目标，corpus 固化入库 |

## 3. 快照测试专用库（手段 6）

| 项目 | 说明 |
|------|------|
| 状态 | 部分落地（34 Intent + Envelope 已用 msgspec.to_builtins 精确断言，但未使用 inline-snapshot/insta 专用库） |
| 原因 | `inline-snapshot` 和 `insta` 未安装 |
| 影响 | 快照更新无 review 审批流程，全量刷新无门禁 |
| 后续 | `pip install inline-snapshot`，将 34 Intent 快照迁移为内联快照，建立 review 审批流程 |

## 4. 性能回归基线对比（手段 8）

| 项目 | 说明 |
|------|------|
| 状态 | 部分落地（4 条基准测试，但无 baseline.json 对比机制） |
| 原因 | 尚未建立 baseline.json 文件 |
| 后续 | 运行 `pytest --benchmark-save=baseline` 生成 baseline.json，CI 中添加 `--benchmark-compare` 步骤，退化 >3% 阻塞 |

## 5. Rust/Go 测试未运行验证

| 项目 | 说明 |
|------|------|
| 状态 | Rust 74 条 + Go 17 条测试未在本会话中运行 |
| 原因 | `cargo test` 被系统阻止（混合编译+验证），`go test` 未尝试 |
| 后续 | 手动运行 `cd corecore && cargo test --lib` 和 `cd watchdog && go test -count=1 ./...` |

## 6. httpx 依赖缺失

| 项目 | 说明 |
|------|------|
| 状态 | `tests/integration/test_endpoints.py` 中 4 条 TestClient 测试被 skip |
| 原因 | `httpx` 未安装（FastAPI TestClient 的依赖） |
| 后续 | `pip install httpx` 后测试自动激活 |

## 7. 剩余 FFI 暴露面（6/14 未覆盖）

| 未覆盖 | 原因 |
|--------|------|
| encode_intents | 需 msgspec 序列化链测试 |
| encode_send_result | 同上 |
| CircuitBreakerRegistry | 已有 test_circuit_breaker_ffi.py 覆盖 |
| TokenBucket (Python 侧) | 已有 test_rate_limit_ffi.py 覆盖 |
| SlidingWindow (Python 侧) | 已有 test_rate_limit_ffi.py 覆盖 |
| RuleEngine match_single/match_batch 完整语义 | 已有 test_orchestrator_rule_engine_ffi.py 基础覆盖 |

## 8. 平台差异测试

| 项目 | 说明 |
|------|------|
| 状态 | Go 侧 `process_linux.go` vs `process_windows.go` 语义分叉无测试 |
| 原因 | 需要真子进程测试（`exec.Command("sleep", "30")`），跨平台 CI 环境 |
| 后续 | 创建 `process_test.go`，使用真子进程验证 SIGTERM→宽限→SIGKILL 序列 |

## 9. TestClient 端点测试

| 项目 | 说明 |
|------|------|
| 状态 | 已创建 6 条测试，但因 httpx 缺失被 skip |
| 后续 | `pip install httpx` 后激活 |

## 10. 突变测试存活率阈值

| 项目 | 说明 |
|------|------|
| 状态 | `mutation_gate.ps1` 无存活率阈值 |
| 后续 | 在 `check.ps1` 中添加 `--threshold` 参数，存活率 > 30% 阻塞 CI |