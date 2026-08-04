# workflows — Saga 持久化适配器

> 为 `corepkg.orchestration.Saga` 提供持久化、历史查询、告警通知。
> 设计目标：把 Saga 的运行状态"落盘 + 可查询 + 可通知"，与 Saga 引擎本身解耦。

## 目录结构

```
workflows/
├── __init__.py        统一出口
├── base.py            SagaStore Protocol + SagaStoreHook + SagaStoreError / SagaNotFoundError / SagaSerializationError
├── memory_store.py    MemorySagaStore（进程内 dict，测试用）
├── duckdb_store.py    DuckDbSagaStore（多 worker 并发生产，v1 首选）
├── history.py         SagaHistory + SagaRecord + StepRecord + SagaStats
└── notifier.py        SagaNotifier + SagaNotifierGroup + SagaAlertPolicy
```

## SagaStore Protocol

```python
class SagaStore(Protocol):
    async def put(saga_id, workflow_name, steps) -> None: ...
    async def get(saga_id) -> dict[str, Any] | None: ...
    async def list_by_status(status) -> list[str]: ...
    async def list_running() -> list[str]: ...
    async def list_failed() -> list[str]: ...
    async def delete(saga_id) -> bool: ...
    async def exists(saga_id) -> bool: ...
    async def list_by_workflow(workflow_name) -> list[str]: ...
    async def list_by_workflow_and_status(workflow_name, status) -> list[str]: ...
    async def list_by_time_range(start, end, *, workflow_name=None, status=None) -> list[str]: ...
    async def list_recent(limit=100) -> list[str]: ...
    async def cleanup(max_age_seconds) -> int: ...
```

参数含义：

- `start` / `end` / `max_age_seconds` 均为 UNIX 时间戳（float），避免应用层格式解析
- `list_by_time_range` 走 DuckDB 引擎层过滤（`updated_at BETWEEN start AND end`），避免先 `list_recent` 再内存过滤的全表扫描
- `cleanup` 返回实际删除的数量

异常体系：

| 异常 | 触发场景 |
| --- | --- |
| `SagaStoreError` | 基类 |
| `SagaNotFoundError(saga_id)` | `get` / `delete` 一个不存在的 saga |
| `SagaSerializationError(saga_id, reason)` | steps JSON 反序列化失败 |

## SagaStoreHook

```python
class SagaStoreHook(Protocol):
    async def before_put(self, saga_id, workflow_name, steps) -> None: ...
    async def after_put(self, saga_id, workflow_name, steps) -> None: ...
```

由具体 store 在 `put()` 前后自动调用。

## DuckDbSagaStore（生产首选）

```python
from adapters.workflows import DuckDbSagaStore, SagaStoreHook

store = DuckDbSagaStore("saga.db")
# 异步上下文管理器自动 close
async with store:
    await store.put("saga-123", "order_process", steps=[
        {"name": "validate", "status": "done"},
        {"name": "charge", "status": "running"},
    ])
    data = await store.get("saga-123")

# 索引
# - idx_sagas_workflow_name
# - idx_sagas_updated_at
# - idx_sagas_last_status

# Hook
class AuditHook:
    async def before_put(self, saga_id, workflow_name, steps):
        print(f"about to put {saga_id}")
    async def after_put(self, saga_id, workflow_name, steps):
        print(f"put {saga_id} ok")

hooked = store.with_hooks([AuditHook()])
```

表结构：

```sql
CREATE TABLE sagas (
    saga_id        VARCHAR PRIMARY KEY,
    workflow_name  VARCHAR NOT NULL,
    steps_json     VARCHAR NOT NULL,
    last_status    VARCHAR NOT NULL,
    updated_at     DOUBLE NOT NULL
)
```

特性：

- 单文件嵌入式数据库，**支持多 worker 并发写入**
- `path` 接受字符串或 `Path`
- `with_hooks(hooks)` 返回共享同一数据库文件 + 新 hooks 的实例
- `last_status` 字段冗余存储（便于 `list_by_status` 走索引，避免 JSON 解析）

依赖：`pip install duckdb`

## MemorySagaStore（测试用）

```python
from adapters.workflows import MemorySagaStore

store = MemorySagaStore()
await store.put("saga-1", "wf", [{"status": "running"}])
print(await store.get("saga-1"))
```

进程内 dict，单进程单线程；适合单元测试。

## SagaHistory

历史查询服务，自动 `deserialize` store 返回的 dict 为 `SagaRecord`。

```python
from adapters.workflows import SagaHistory, DuckDbSagaStore
from datetime import datetime, timedelta, UTC

store = DuckDbSagaStore("saga.db")
history = SagaHistory(store)

# 单条
record = await history.get("saga-123")
print(record.status, record.is_running, record.is_done, record.is_failed)

# 按工作流
records = await history.list_by_workflow("order_process", limit=50)
records = await history.list_by_workflow(
    "order_process", limit=50, status_filter="failed",
)

# 时间范围
yesterday = datetime.now(tz=UTC) - timedelta(days=1)
records = await history.list_by_time_range(
    start=yesterday,
    end=datetime.now(tz=UTC),
    status_filter="failed",
    workflow_name="order_process",
)

# 运行中 / 失败
running = await history.list_running()
failed = await history.list_failed(since=yesterday, workflow_name="order_process")

# 步骤级历史
steps = await history.get_step_history("saga-123")

# 统计聚合
stats = await history.get_stats("order_process", since=yesterday)
print(f"成功率: {stats.success_rate * 100:.1f}%")
```

`SagaRecord` 字段：

| 字段 | 含义 |
| --- | --- |
| `saga_id` | Saga 唯一 ID |
| `workflow_name` | 工作流名称 |
| `steps` | 步骤列表（每项 dict 含 `name` / `status` / `error` / `result`） |
| `updated_at` | 最后更新时间（datetime，UTC） |

`SagaRecord` 上的便捷属性：

- `last_step` — 最后一步
- `status` — 最后一步的 status
- `is_running` — status == "running"
- `is_done` — status == "done"
- `is_failed` — status ∈ {failed, compensated, compensate_failed}

`SagaStats` 字段：`total_count / done_count / failed_count / running_count / avg_duration_seconds / success_rate`。

## SagaNotifier

订阅 `EventBus` 的 `SagaCompleted` 事件，按状态发送钉钉通知。

```python
from adapters.workflows import SagaNotifier
from adapters.messaging import BotInstance

bus = ...
bot = BotInstance(name="...", app_key=..., app_secret=...)  # pragma: allowlist secret

# 1. 订阅所有状态
notifier = SagaNotifier(
    bus=bus,
    bot=bot,
    channel="saga-alerts",
    notify_text="🔔 Saga {saga_id} [{workflow_name}] {emoji} {status}",
)
notifier.subscribe()
# ...later...
notifier.unsubscribe()

# 2. 只通知失败
notifier = SagaNotifier(
    bus=bus,
    bot=bot,
    channel="saga-alerts",
    notify_on=("failed", "compensate_failed"),
)

# 3. 上下文管理器
async with SagaNotifier(bus, bot, channel="saga-alerts") as n:
    await saga.run(env)
```

通知模板支持占位符：`{saga_id}` `{workflow_name}` `{status}` `{emoji}`。

- 状态 emoji 自动映射：DONE → ✅ / FAILED → ❌ / COMPENSATED → ↩️ / COMPENSATE_FAILED → ⚠️
- `trace_id` 字段如果存在，会追加到通知末尾

## SagaAlertPolicy

细粒度策略：

```python
from adapters.workflows import SagaAlertPolicy

# 只在失败时通知
policy = SagaAlertPolicy(failed_only=True)

# 仅当 saga 运行超过 5 分钟才通知
policy = SagaAlertPolicy(long_running_threshold_seconds=300.0)

# 组合
policy = SagaAlertPolicy(failed_only=True, long_running_threshold_seconds=300.0)

policy.should_notify(event)  # True / False
```

行为说明：

- `failed_only=True` — 仅 `failed` / `compensate_failed` 返回 True
- `long_running_threshold=X` — 仅当 `event.duration_seconds >= X` 返回 True
- 两者可组合

## SagaNotifierGroup

多个 `SagaNotifier` 按策略分发：

```python
from adapters.workflows import (
    SagaNotifier, SagaNotifierGroup, SagaAlertPolicy,
)

group = SagaNotifierGroup(bus)

# 只通知失败
group.add(
    SagaNotifier(bot=bot1, channel="saga-alerts"),
    policy=SagaAlertPolicy(failed_only=True),
)

# 超长运行告警（5 分钟以上）
group.add(
    SagaNotifier(bot=bot2, channel="ops"),
    policy=SagaAlertPolicy(long_running_threshold_seconds=300.0),
)

# 所有事件都通知
group.add(SagaNotifier(bot=bot3, channel="all"))

group.subscribe()

# 上下文管理器
async with group:
    await saga.run(env)
```

`SagaNotifierGroup` 模式下：`notifier.subscribe()` 不再单独触发，group 统一订阅 `SagaCompleted` 然后 `_dispatch` 内部检查 `policy` 后调用 `notifier.notify()`。`notify_on` 过滤在 group 模式下被 policy 完全替代。

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 替换存储后端（PG / Redis） | 实现 `SagaStore` Protocol |
| Saga 审计 / SQL 白名单 | `SagaStoreHook` |
| 业务侧统计查询 | `SagaHistory.get_stats` |
| 多渠道通知 | `SagaNotifierGroup` |
| 自定义告警策略 | `SagaAlertPolicy.should_notify` |
| 业务"半透传" Saga | `DuckDbSagaStore.with_hooks` 共享底层 DB |
