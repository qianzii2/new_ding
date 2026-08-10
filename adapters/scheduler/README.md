# scheduler — 定时任务适配器

> 只负责"时间触发 → Envelope"，不涉及业务排班。

## 目录结构

```
scheduler/
├── __init__.py          统一出口
├── base.py              调度基类、CalendarSpec、触发器规格
├── tick.py             TickSource + TickSpec
├── interval.py          IntervalSource + IntervalTask
├── manager.py          SchedulerManager
├── persistence.py       SchedulerPersistence + SchedulerState + TriggerRecord
└── metrics.py          SchedulerMetricsCollector + TriggerMetrics
```

## 调度基类

`SchedulerSource` 统一生命周期管理（继承 `Source`），提供启动/停止/暂停/恢复接口。

```python
from adapters.scheduler import SchedulerSource

class SchedulerSource(Source):
    class State(Enum):
        STOPPED = auto()
        RUNNING = auto()
        PAUSED = auto()
```

## CalendarSpec

```python
from adapters.scheduler import CalendarSpec

# 工厂
weekdays_only = CalendarSpec.weekdays_only()
weekends_only = CalendarSpec.weekends_only()
empty = CalendarSpec.empty()

# 自定义排除
custom = CalendarSpec(
    exclude_dates={"2026-10-01", "2026-10-02"},
    exclude_weekdays={5, 6},  # 周末
)
```

## TickSource

每日 HH:MM 触发：

```python
from adapters.scheduler import TickSource, TickSpec, CalendarSpec

source = TickSource(
    name="tick",
    ticks=[
        TickSpec(id="morning", at="08:00", env_type="job.morning"),
        TickSpec(id="workday", at="09:00", env_type="job.daily", 
                 calendar=CalendarSpec.weekdays_only()),
    ],
)

# 暂停 / 恢复
source.pause_tick("daily")
source.resume_tick("daily")
```

## IntervalSource

固定间隔触发，支持指数退避：

```python
from adapters.scheduler import IntervalSource, IntervalTriggerSpec

source = IntervalSource(name="interval")
source.add_task(
    IntervalTriggerSpec(
        id="heartbeat",
        interval_seconds=300,  # 5 分钟
        env_type="system.heartbeat",
        backoff_multiplier=2.0,  # 失败后 2 倍退避
        max_backoff_seconds=1800.0,  # 最大 30 分钟
    )
)
```

## SchedulerManager

统一管理多个 SchedulerSource：

```python
from adapters.scheduler import SchedulerManager

manager = SchedulerManager()
manager.add_source(TickSource(name="tick"))
manager.add_source(IntervalSource(name="interval"))

await manager.start(dispatch_fn)
await manager.stop()

manager.pause_source("tick")
manager.resume_source("tick")
```

## SchedulerPersistence

持久化触发状态：

```python
from adapters.scheduler import SchedulerPersistence
from adapters.storage import JsonFileStorage

storage = JsonFileStorage("./data")
persist = SchedulerPersistence(storage)

await persist.record_fire("task1", success=True)
should_fire = await persist.should_fire("task1", max_per_day=5)
```

## SchedulerMetricsCollector

```python
from adapters.scheduler import SchedulerMetricsCollector

collector = SchedulerMetricsCollector("my_scheduler")
collector.record_fire("task1", success=True)
collector.record_fire("task1", success=False, error="timeout")

metrics = collector.get_metrics()
for m in metrics:
    print(m.task_id, m.success_rate)
```

## 公共 API

```python
from adapters.scheduler import (
    # 基类和规格
    CalendarSpec, TriggerSpec, DailyTriggerSpec, IntervalTriggerSpec,
    SchedulerSource, TriggerMode,
    # TickSource
    TickSource, TickSpec,
    # IntervalSource
    IntervalSource, IntervalTask,
    # Manager
    SchedulerManager,
    # Persistence
    SchedulerPersistence, SchedulerState, TriggerRecord,
    # Metrics
    SchedulerMetrics, SchedulerMetricsCollector, TriggerMetrics,
)
```
