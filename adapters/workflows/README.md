# workflows — Saga 持久化适配器

> 为 `corepkg.orchestration.Saga` 提供持久化、历史查询、告警通知。

## 目录结构

```
workflows/
├── __init__.py
├── base.py          SagaStore Protocol + SagaStoreHook
├── memory_store.py  MemorySagaStore（测试用）
├── duckdb_store.py  DuckDbSagaStore（生产用）
├── history.py       SagaHistory + SagaRecord + SagaStats
└── notifier.py     SagaNotifier + SagaNotifierGroup + SagaAlertPolicy
```

## SagaStore Protocol

```python
class SagaStore(Protocol):
    async def put(saga_id, workflow_name, steps) -> None: ...
    async def get(saga_id) -> dict: ...
    async def list_by_status(status) -> list[str]: ...
    async def delete(saga_id) -> bool: ...
    async def cleanup(max_age_seconds) -> int: ...
```

## DuckDbSagaStore

生产首选，支持多 worker 并发：

```python
from adapters.workflows import DuckDbSagaStore

store = DuckDbSagaStore("saga.db")

async with store:
    await store.put("saga-123", "order_process", steps=[
        {"name": "validate", "status": "done"},
        {"name": "charge", "status": "running"},
    ])
    data = await store.get("saga-123")
```

## SagaHistory

历史查询 + 统计聚合：

```python
from adapters.workflows import SagaHistory

history = SagaHistory(store)

record = await history.get("saga-123")
records = await history.list_by_workflow("order_process", limit=50)
stats = await history.get_stats("order_process")
print(f"成功率: {stats.success_rate * 100:.1f}%")
```

## SagaNotifier

订阅 `SagaCompleted` 事件发送通知：

```python
from adapters.workflows import SagaNotifier

notifier = SagaNotifier(
    bus=event_bus,
    bot=bot,
    channel="saga-alerts",
    notify_text="🔔 Saga {saga_id} [{workflow_name}] {emoji} {status}",
)
notifier.subscribe()

# 只通知失败
notifier = SagaNotifier(
    bus=event_bus, bot=bot, channel="saga-alerts",
    notify_on=("failed", "compensate_failed"),
)
```

## SagaNotifierGroup

多策略分发：

```python
from adapters.workflows import SagaNotifierGroup, SagaAlertPolicy

group = SagaNotifierGroup(bus)

group.add(
    SagaNotifier(bot=bot1, channel="alerts"),
    policy=SagaAlertPolicy(failed_only=True),
)

group.add(
    SagaNotifier(bot=bot2, channel="ops"),
    policy=SagaAlertPolicy(long_running_threshold_seconds=300.0),
)

group.subscribe()
```

## 公共 API

```python
from adapters.workflows import (
    SagaStore, SagaStoreHook, SagaStoreError,
    SagaNotFoundError, SagaSerializationError,
    MemorySagaStore, DuckDbSagaStore,
    SagaHistory, SagaRecord, SagaStats, StepRecord,
    SagaNotifier, SagaNotifierGroup, SagaAlertPolicy,
)
```
