# 统一执行计划 (Execution Plan)

> 阶段2C产出物。合并 gap-report.md 与 test-audit.md，按优先级排序的执行计划。

---

## 一、执行排序

默认排序规则：
1. **毒化项**（非确定性/顺序依赖，污染一切后续判断）
2. **P0 缺口** + 对应重写/升级
3. **删除与合并**（垃圾/冗余）
4. **P1 缺口** + 重写/升级
5. **基建抽取收尾**

---

## 二、第1波：毒化项（确定性修复）

| # | 来源 | 行动 | 文件 | 详情 |
|---|------|------|------|------|
| D1 | audit | 小修 | `test_envelope.py` | `test_envelope_received_at` 固定时间戳 |
| D2 | audit | 小修 | `test_trace_audit.py` | 固定 `time.time()` 和 `datetime.now()` |
| D3 | audit | 小修 | `test_health.py` | 固定 `time.time()` 和 `asyncio.sleep` |
| D4 | audit | 小修 | `test_rate_limit.py` | 确保限流器使用确定性时间 |
| D5 | audit | 小修 | `test_resilience.py` | 使用 `CircuitBreaker` 参数化而非真实时间 |

---

## 三、第3波：P0 缺口填补与对应重写/升级

| # | 缺口 | 行动 | 新建/重写 | 目标文件 | 场景卡 |
|---|------|------|-----------|----------|--------|
| P0-01 | GAP-001 | 新建 | 新建 | `tests/unit/corepkg/orchestration/test_saga_compensation.py` | SC-001 |
| P0-02 | GAP-001 | 升级 | test_saga.py | 补补偿逆序断言 | SC-001 |
| P0-03 | GAP-002 | 新建 | 新建 | `tests/unit/corepkg/orchestration/test_saga_recovery.py` | SC-002 |
| P0-04 | GAP-003 | 新建 | 新建 | `tests/unit/corepkg/runtime/test_idempotency_fence.py` | SC-003 |
| P0-05 | GAP-004 | 新建 | 新建 | `tests/concurrency/test_idempotency_concurrent.py` | SC-004 |
| P0-06 | GAP-005 | 新建 | 新建 | `tests/unit/corepkg/crosscutting/test_audit_integrity.py` | SC-005 |
| P0-07 | GAP-006 | 新建 | 新建 | `tests/unit/corepkg/crosscutting/test_trace_immutability.py` | SC-006 |
| P0-08 | GAP-007 | 新建 | 新建 | `tests/integration/test_yaml_extra_forbid.py` | SC-007 |
| P0-09 | GAP-008 | 新建 | 新建 | `tests/integration/test_yaml_env_expansion.py` | SC-008 |
| P0-10 | GAP-009 | 新建 | 新建 | `tests/unit/corepkg/contracts/test_envelope_roundtrip.py` | SC-009 |
| P0-11 | GAP-010 | 新建 | 新建 | `tests/unit/app/test_serializer_cycle.py` | SC-010 |
| P0-12 | GAP-011 | 升级 | test_trace_audit.py | 补采样率精确边界 | SC-011 |
| P0-13 | GAP-012 | 新建 | 新建 | `tests/unit/corepkg/crosscutting/test_otel_sampling.py` | SC-012 |

---

## 四、第4波：删除与合并

| # | 来源 | 行动 | 详情 | 保障去向 |
|---|------|------|------|----------|
| DEL-01 | audit | 删除 | 恒真断言测试 | 对应行为已在 P0 新建中覆盖 |
| DEL-02 | audit | 合并 | 重复 sender 测试 | 合并为 1 条 |
| DEL-03 | audit | 删除 | 同义反复测试 | 无独立保障 |

---

## 五、第5波：P1 缺口填补与重写/升级

| # | 缺口 | 行动 | 目标文件 | 场景卡 |
|---|------|------|----------|--------|
| P1-01 | GAP-020 | 新建 | `tests/unit/corepkg/runtime/test_circuit_breaker_half_open.py` | SC-020 |
| P1-02 | GAP-021 | 新建 | 同上 | SC-021 |
| P1-03 | GAP-022 | 升级 | `test_rate_limit.py` | SC-022 |
| P1-04 | GAP-023 | 升级 | `test_resilience.py` | SC-023 |
| P1-05 | GAP-024 | 新建 | `test_resilience.py` | SC-024 |
| P1-06 | GAP-025 | 升级 | `test_health.py` | SC-025 |
| P1-07 | GAP-026 | 升级 | `test_health.py` | SC-026 |
| P1-08 | GAP-027 | 升级 | `test_health.py` | SC-027 |
| P1-09 | GAP-033 | 升级 | `test_event_bus.py` | SC-033 |
| P1-10 | GAP-034 | 新建 | `tests/unit/corepkg/contracts/test_commands.py` | SC-034 |
| P1-11 | GAP-035 | 新建 | 同上 | SC-035 |
| P1-12 | GAP-041 | 新建 | `tests/unit/app/test_app_lifecycle.py` | SC-041 |

---

## 六、第6波：P2 缺口

| # | 缺口 | 行动 | 目标文件 |
|---|------|------|----------|
| P2-01 | GAP-050 | 新建 | 爬虫相关测试 |
| P2-02 | GAP-051 | 新建 | 数据库连接测试 |
| P2-03 | GAP-052 | 新建 | DuckDB Saga 测试 |
| P2-04 | GAP-053 | 新建 | Scheduler 重置测试 |
| P2-05 | GAP-055 | 新建 | 日志分类测试 |
| P2-06 | GAP-056 | 新建 | 日志级别覆盖测试 |
| P2-07 | GAP-057 | 升级 | test_trace_audit.py |

---

## 七、基建抽取（收尾）

| # | 基建 | 说明 |
|---|------|------|
| INFRA-01 | 虚拟时钟 | 基于 `freezegun` 或自定义 `TimeProvider` 统一时间注入 |
| INFRA-02 | 网络故障注入 | 基于 `aiohttp` mock transport 或 `websockets` test server |
| INFRA-03 | 契约兜底 fixture | 每个 mock 挂 `is_protocol_compliant` 检查 |
| INFRA-04 | 测试 fixtures 抽取 | 从 conftest.py 提取重复的 Envelope/Peer/Handler 构造 |

---

## 八、预估工作量

| 波次 | 条目数 | 预估工时 |
|------|--------|----------|
| 第1波（毒化） | 5 | 2h |
| 第3波（P0） | 13 | 16h |
| 第4波（删除合并） | 3 | 1h |
| 第5波（P1） | 12 | 12h |
| 第6波（P2） | 7 | 6h |
| 基建 | 4 | 4h |
| **总计** | **44** | **~41h** |