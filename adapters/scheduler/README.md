# scheduler — 定时任务适配器

> **技术层职责**：只负责"时间触发 → Envelope"，不涉及业务排班 / 值班 / 通知策略。
> 与 `features.schedule` 业务排班正交。
> 可对接 `corepkg.runtime.ports.Storage` 实现持久化。

## 目录结构

```
scheduler/
├── __init__.py         统一出口
├── base.py             SchedulerSource + TriggerSpec + CalendarSpec + TriggerMode
├── tick.py             TickSource + TickSpec  —— 每日 HH:MM 触发
├── interval.py         IntervalSource + IntervalTask  —— 固定间隔触发（含退化）
├── manager.py          SchedulerManager  —— 统一启停 / 暂停 / 恢复
├── persistence.py      SchedulerPersistence + SchedulerState + TriggerRecord
└── metrics.py          SchedulerMetricsCollector + SchedulerMetrics + TriggerMetrics
```

## 设计要点

- **统一基类**：`SchedulerSource` 继承 `corepkg.runtime.source.Source`，统一 `start / stop / pause / resume`，统一状态机 `STOPPED / RUNNING / PAUSED`。
- **触发器规格**：`TriggerSpec` 为基类，`DailyTriggerSpec`（at 字段 HH:MM）、`IntervalTriggerSpec`（interval_seconds / 退避乘数 / 最大退避）继承。
- **日历排除**：`CalendarSpec` 支持 `exclude_dates` / `exclude_weekdays` / `exclude_holidays`；提供 `CalendarSpec.weekdays_only()` / `weekends_only()` / `empty()` 工厂。
- **计数限制**：`max_fire_per_day=0` 表示不限制。
- **不退避 jitter**：`IntervalTriggerSpec.jitter_seconds` 字段保留但当前实现已禁用（仅作 API 兼容）。
- **指数退避**：`IntervalTask` 连续失败会按 `backoff_multiplier` 退避，最大退避 `max_backoff_seconds`（默认 1800 秒）。

## CalendarSpec

```python
from adapters.scheduler import CalendarSpec

# 工厂
weekdays_only = CalendarSpec.weekdays_only()   # 排除周末
weekends_only = CalendarSpec.weekends_only()   # 排除工作日
empty = CalendarSpec.empty()                   # 不做排除

# 自定义
custom = CalendarSpec(
    exclude_dates=frozenset({"2026-10-01", "2026-10-02", "2026-10-03"}),  # 国庆
    exclude_weekdays=frozenset({5, 6}),        # + 周末
    exclude_holidays=frozenset({"2026-02-09"}),
)

# 判断
from datetime import datetime, UTC
custom.is_excluded(datetime(2026, 10, 1, 8, 0, tzinfo=UTC))  # True
```

## TickSource

本地时间每日固定 `HH:MM` 触发；构造 `Envelope(source.kind=TICK)` 走 `dispatch_fn`。

```python
from adapters.scheduler import TickSource, TickSpec, CalendarSpec

# 基础
source = TickSource(
    name="tick",
    ticks=[
        TickSpec(id="morning", at="08:00", env_type="job.morning"),
        TickSpec(id="night", at="22:00", env_type="job.night"),
    ],
)

# 工作日 09:00
source.add_tick(
    TickSpec(
        id="daily",
        at="09:00",
        env_type="job.daily",
        calendar=CalendarSpec.weekdays_only(),
        max_fire_per_day=5,
    )
)

# 触发前 / 触发后钩子
async def before(task_id: str) -> None:
    print(f"about to fire {task_id}")
source.add_before_fire_hook(before)

def after(task_id: str, success: bool) -> None:
    print(f"fired {task_id} success={success}")
source.add_after_fire_hook(after)

# 暂停 / 恢复 单个 tick
source.pause_tick("daily")
source.resume_tick("daily")
```

## IntervalSource

固定间隔触发，**支持指数退避**（连续失败时）。

```python
from adapters.scheduler import IntervalSource, IntervalTriggerSpec

source = IntervalSource(name="interval")
source.add_task(
    IntervalTriggerSpec(
        id="heartbeat",
        interval_seconds=300,                # 5 分钟
        env_type="system.heartbeat",
        backoff_multiplier=2.0,              # 失败后 2 倍退避
        max_backoff_seconds=1800.0,          # 最大 30 分钟
        max_fire_per_day=288,                # 24h × 60 / 5 = 288
    )
)

# 检索
task = source.get_task("heartbeat")
print(task.spec.interval_seconds)
```

注意：

- `jitter_seconds` 字段保留但**当前实现已禁用**（仅作 API 兼容）。
- 连续失败按 `backoff_multiplier` 退避，达到 `max_backoff_seconds` 后保持当前间隔。
- 每日触发次数自动按日期切换重置。

## SchedulerManager

统一管理多个 `SchedulerSource` 的启停 / 暂停 / 恢复。

```python
from adapters.scheduler import SchedulerManager, TickSource, IntervalSource

manager = SchedulerManager()
manager.add_source(TickSource(name="tick"))
manager.add_source(IntervalSource(name="interval"))

# 统一启停
await manager.start(dispatch_fn)
await manager.stop()

# 暂停 / 恢复
manager.pause_source("tick")
manager.resume_source("tick")

# 动态增删（运行时也可调用）
manager.add_source(IntervalSource(name="interval2"))
manager.remove_source("interval2")

# 状态查询
print(manager.source_names)
print(manager.is_running)
```

行为保证：

- `start()` 对所有 `source` 依次调用 `start(dispatch_fn)`
- `stop()` 在 `timeout=5s` 内等待所有 source 退出
- Manager 已在运行时再 `add_source()` 会自动启动新 source
- `remove_source()` 运行时会先停止，再移除

## SchedulerPersistence

把触发状态持久化到 `Storage`（重启不丢失，支持每日计数 / 失败计数 / 历史记录）。

```python
from adapters.scheduler import SchedulerPersistence, SchedulerState, TriggerRecord
from adapters.storage import JsonFileStorage

storage = JsonFileStorage("./data")
persist = SchedulerPersistence(storage)

# 记录触发
await persist.record_fire("task1", success=True)

# 检查是否应触发
should_fire = await persist.should_fire("task1", max_per_day=5)

# 读取状态
state: SchedulerState = await persist.get_state("task1")
print(state.fire_count_today, state.consecutive_failures, state.last_success)

# 手动清理过期记录
removed = await persist.cleanup(max_age_seconds=86400)
```

`TriggerRecord` 字段：`(task_id, fired_at, fired_count, success, error)`。

## SchedulerMetricsCollector

收集触发指标 + 健康判定 + Prometheus 导出。

```python
from adapters.scheduler import SchedulerMetricsCollector

collector = SchedulerMetricsCollector("my_scheduler")
collector.register_task("task1")
collector.record_fire("task1", success=True)
collector.record_fire("task1", success=False, error="timeout")

# 摘要
metrics = collector.get_metrics()
for m in metrics:
    print(m.task_id, m.success_rate, m.consecutive_failures)

# 不健康任务
unhealthy = collector.get_unhealthy_tasks(max_consecutive_failures=3)

# Prometheus 导出
prom = collector.export_prometheus()
```

`TriggerMetrics` 字段：`total_fires / successful_fires / failed_fires / last_fired_at / last_success_at / last_failure_at / last_error / consecutive_failures / max_consecutive_failures / success_rate`。

注：`avg_trigger_latency_ms` 当前为占位实现（始终返回 0.0）。

## 扩展场景

| 目标 | 参考 |
| --- | --- |
| 添加 cron 触发 | `TriggerMode.CRON` 已预留 |
| 自定义日历 | 继承 `CalendarSpec` |
| 分布式场景（避免重复触发） | 走 `SchedulerPersistence.should_fire` |
| 触发失败兜底 | `IntervalTriggerSpec.backoff_multiplier` + `max_backoff_seconds` |
| 接入企业内部监控 | `SchedulerMetricsCollector.export_prometheus()` |
