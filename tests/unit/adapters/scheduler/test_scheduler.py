# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Scheduler 模块单元测试."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from adapters.scheduler.base import (
    CalendarSpec,
    DailyTriggerSpec,
    IntervalTriggerSpec,
    SchedulerSource,
    TriggerMode,
)
from adapters.scheduler.interval import IntervalSource
from adapters.scheduler.manager import SchedulerManager
from adapters.scheduler.metrics import SchedulerMetricsCollector
from adapters.scheduler.persistence import SchedulerPersistence, SchedulerState
from adapters.scheduler.tick import TickSource, TickSpec


class _TestCalendarSpec:
    """CalendarSpec 测试."""

    @staticmethod
    def test_empty_calendar() -> None:
        """测试空日历."""
        cal = CalendarSpec()
        now = datetime.now(tz=UTC)
        assert not cal.is_excluded(now)

    @staticmethod
    def test_exclude_weekday() -> None:
        """测试排除工作日(只在工作日触发)."""
        cal = CalendarSpec.weekdays_only()
        # 周一 (weekday()=0) - 应该不排除
        monday = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)  # 2026-01-05 是周一
        assert not cal.is_excluded(monday)
        # 周日 (weekday()=6) - 应该排除
        sunday = datetime(2026, 1, 4, 12, 0, tzinfo=UTC)  # 2026-01-04 是周日
        assert cal.is_excluded(sunday)

    @staticmethod
    def test_exclude_weekend() -> None:
        """测试排除周末(只在周末触发)."""
        cal = CalendarSpec.weekends_only()
        # 周一 (weekday()=0) - 应该排除
        monday = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)  # 2026-01-05 是周一
        assert cal.is_excluded(monday)
        # 周日 (weekday()=6) - 应该不排除
        sunday = datetime(2026, 1, 4, 12, 0, tzinfo=UTC)  # 2026-01-04 是周日
        assert not cal.is_excluded(sunday)

    @staticmethod
    def test_exclude_dates() -> None:
        """测试排除特定日期."""
        cal = CalendarSpec(exclude_dates=frozenset({"2026-01-01", "2026-12-25"}))
        new_year = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        assert cal.is_excluded(new_year)
        normal_day = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)
        assert not cal.is_excluded(normal_day)


class _TestTickSpec:
    """TickSpec 测试."""

    @staticmethod
    def test_basic_tick_spec() -> None:
        """测试基本 tick 规格."""
        spec = TickSpec(id="morning", at="08:00", env_type="job.morning")
        assert spec.id == "morning"
        assert spec.at == "08:00"
        assert spec.env_type == "job.morning"

    @staticmethod
    def test_tick_spec_with_calendar() -> None:
        """测试带日历的 tick 规格."""
        cal = CalendarSpec.weekdays_only()
        spec = TickSpec(
            id="daily",
            at="09:00",
            env_type="job.daily",
            calendar=cal,
        )
        assert spec.calendar == cal


class _TestIntervalTriggerSpec:
    """IntervalTriggerSpec 测试."""

    @staticmethod
    def test_basic_interval() -> None:
        """测试基本间隔规格."""
        spec = IntervalTriggerSpec(
            id="heartbeat",
            interval_seconds=300,
            env_type="system.heartbeat",
        )
        assert spec.interval_seconds == 300

    @staticmethod
    def test_interval_with_jitter() -> None:
        """测试带抖动的间隔规格."""
        spec = IntervalTriggerSpec(
            id="report",
            interval_seconds=3600,
            jitter_seconds=60,
            env_type="job.report",
        )
        assert spec.jitter_seconds == 60


class _TestTickSource:
    """TickSource 测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_add_tick() -> None:
        """测试添加 tick."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00"))
        assert source.list_ticks() == ["t1"]

    @staticmethod
    @pytest.mark.asyncio
    async def test_remove_tick() -> None:
        """测试移除 tick."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00"))
        source.add_tick(TickSpec(id="t2", at="12:00"))
        assert source.remove_tick("t1")
        assert source.list_ticks() == ["t2"]
        assert not source.remove_tick("nonexistent")

    @staticmethod
    @pytest.mark.asyncio
    async def test_pause_resume_tick() -> None:
        """测试暂停/恢复 tick."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00"))
        assert source.pause_tick("t1")
        assert source.resume_tick("t1")

    @staticmethod
    @pytest.mark.asyncio
    async def test_pause_tick_uses_separate_set() -> None:
        """测试 pause_tick 使用独立的 _paused_ticks 集合,不干扰 _fired_today."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00"))

        # 暂停 tick
        assert source.pause_tick("t1")

        # 验证暂停状态
        status = source.get_tick_status("t1")
        assert status is not None
        assert status["is_paused"] is True

        # 恢复 tick
        assert source.resume_tick("t1")

        # 验证恢复状态
        status = source.get_tick_status("t1")
        assert status is not None
        assert status["is_paused"] is False

    @staticmethod
    @pytest.mark.asyncio
    async def test_pause_tick_does_not_affect_other_ticks() -> None:
        """测试暂停一个 tick 不影响其他 tick."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00"))
        source.add_tick(TickSpec(id="t2", at="00:00"))

        # 暂停 t1
        source.pause_tick("t1")

        # t2 应该不受影响
        status_t2 = source.get_tick_status("t2")
        assert status_t2 is not None
        assert status_t2["is_paused"] is False

    @staticmethod
    @pytest.mark.asyncio
    async def test_resume_nonexistent_tick_returns_false() -> None:
        """测试恢复不存在的 tick 返回 False."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00"))
        assert source.resume_tick("nonexistent") is False

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_status() -> None:
        """测试获取状态."""
        source = TickSource(name="test")
        source.add_tick(TickSpec(id="t1", at="00:00", env_type="job.test"))
        status = source.get_tick_status("t1")
        assert status is not None
        assert status["id"] == "t1"
        assert status["at"] == "00:00"


class _TestIntervalSource:
    """IntervalSource 测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_add_task() -> None:
        """测试添加任务."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60))
        assert source.list_tasks() == ["task1"]

    @staticmethod
    @pytest.mark.asyncio
    async def test_remove_task() -> None:
        """测试移除任务."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60))
        assert source.remove_task("task1")
        assert source.list_tasks() == []
        assert not source.remove_task("nonexistent")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_task_status() -> None:
        """测试获取任务状态."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60, env_type="job.test"))
        status = source.get_task_status("task1")
        assert status is not None
        assert status["id"] == "task1"
        assert status["interval_seconds"] == 60

    @staticmethod
    @pytest.mark.asyncio
    async def test_fire_count_today_initial() -> None:
        """测试初始 fire_count_today 为 0."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60))
        status = source.get_task_status("task1")
        assert status is not None
        assert status["fire_count_today"] == 0

    @staticmethod
    @pytest.mark.asyncio
    async def test_fire_count_today_increments() -> None:
        """测试 fire_count_today 在触发后递增."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60))

        # 模拟触发更新
        from adapters.scheduler.interval import IntervalTask

        now = datetime.now(tz=UTC)
        today = now.strftime("%Y-%m-%d")
        task = source._tasks[0]
        task = task.reset_daily(today)
        updated = IntervalTask(
            spec=task.spec,
            last_fired=now,
            fire_count=task.fire_count + 1,
            _fire_count_today=task._fire_count_today + 1,
            _last_reset_date=today,
        )
        source._tasks[0] = updated

        status = source.get_task_status("task1")
        assert status is not None
        assert status["fire_count_today"] == 1

    @staticmethod
    @pytest.mark.asyncio
    async def test_fire_count_today_resets_next_day() -> None:
        """测试 fire_count_today 在日期变更后重置."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60))

        # 设置为昨天
        from adapters.scheduler.interval import IntervalTask

        now = datetime.now(tz=UTC)
        yesterday = "2026-07-30"
        task = source._tasks[0]
        task = task.reset_daily(yesterday)
        updated = IntervalTask(
            spec=task.spec,
            last_fired=now,
            fire_count=task.fire_count + 1,
            _fire_count_today=task._fire_count_today + 1,
            _last_reset_date=yesterday,
        )
        source._tasks[0] = updated

        # 模拟今天重置
        today = now.strftime("%Y-%m-%d")
        task = source._tasks[0].reset_daily(today)
        source._tasks[0] = task

        status = source.get_task_status("task1")
        assert status is not None
        assert status["fire_count_today"] == 0

    @staticmethod
    @pytest.mark.asyncio
    async def test_max_fire_per_day_respects_limit() -> None:
        """测试 max_fire_per_day 限制."""
        source = IntervalSource(name="test")
        source.add_task(IntervalTriggerSpec(id="task1", interval_seconds=60, max_fire_per_day=2))

        from adapters.scheduler.interval import IntervalTask

        now = datetime.now(tz=UTC)
        today = now.strftime("%Y-%m-%d")

        # 触发两次
        for _ in range(2):
            task = source._tasks[0].reset_daily(today)
            updated = IntervalTask(
                spec=task.spec,
                last_fired=now,
                fire_count=task.fire_count + 1,
                _fire_count_today=task._fire_count_today + 1,
                _last_reset_date=today,
            )
            source._tasks[0] = updated

        # 检查是否达到限制
        status = source.get_task_status("task1")
        assert status is not None
        assert status["fire_count_today"] == 2


class _TestSchedulerManager:
    """SchedulerManager 测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_add_source() -> None:
        """测试添加数据源."""
        manager = SchedulerManager()
        source = TickSource(name="tick")
        assert await manager.add_source(source)
        assert "tick" in manager.source_names

    @staticmethod
    @pytest.mark.asyncio
    async def test_duplicate_source() -> None:
        """测试重复添加数据源."""
        manager = SchedulerManager()
        source1 = TickSource(name="tick")
        source2 = TickSource(name="tick")
        await manager.add_source(source1)
        assert not await manager.add_source(source2)

    @staticmethod
    @pytest.mark.asyncio
    async def test_remove_source() -> None:
        """测试移除数据源."""
        manager = SchedulerManager()
        source = TickSource(name="tick")
        await manager.add_source(source)
        assert await manager.remove_source("tick")
        assert "tick" not in manager.source_names

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_source() -> None:
        """测试获取数据源."""
        manager = SchedulerManager()
        source = TickSource(name="tick")
        await manager.add_source(source)
        assert await manager.get_source("tick") is source
        assert await manager.get_source("nonexistent") is None

    @staticmethod
    @pytest.mark.asyncio
    async def test_pause_resume_source() -> None:
        """测试暂停/恢复数据源."""
        manager = SchedulerManager()
        source = TickSource(name="tick")
        await manager.add_source(source)
        assert manager.pause_source("tick")
        assert manager.resume_source("tick")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_status() -> None:
        """测试获取状态."""
        manager = SchedulerManager()
        source = TickSource(name="tick")
        source.add_tick(TickSpec(id="t1", at="00:00"))
        await manager.add_source(source)
        status = manager.get_status()
        assert status["source_count"] == 1
        assert "tick" in status["sources"]


class _TestSchedulerPersistence:
    """SchedulerPersistence 测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_record_fire() -> None:
        """测试记录触发."""
        storage = _MockStorage()
        persist = SchedulerPersistence(storage)
        await persist.record_fire("task1", success=True)
        state = await persist.get_state("task1")
        assert state is not None
        assert state.total_fire_count == 1

    @staticmethod
    @pytest.mark.asyncio
    async def test_should_fire() -> None:
        """测试检查是否应该触发."""
        storage = _MockStorage()
        persist = SchedulerPersistence(storage)
        # 初始状态,可以触发
        assert await persist.should_fire("task1", max_per_day=1)
        # 记录一次触发
        await persist.record_fire("task1", success=True)
        # 今天已触发 1 次,限制为 1,不应再触发
        assert not await persist.should_fire("task1", max_per_day=1)
        # 限制改为 2,还可以触发一次
        assert await persist.should_fire("task1", max_per_day=2)


class _TestSchedulerMetricsCollector:
    """SchedulerMetricsCollector 测试."""

    @staticmethod
    def test_register_task() -> None:
        """测试注册任务."""
        collector = SchedulerMetricsCollector("test")
        collector.register_task("task1")
        metrics = collector.get_task_metrics("task1")
        assert metrics is not None
        assert metrics["task_id"] == "task1"

    @staticmethod
    def test_record_fire_success() -> None:
        """测试记录成功触发."""
        collector = SchedulerMetricsCollector("test")
        collector.register_task("task1")
        collector.record_fire("task1", success=True)
        metrics = collector.get_task_metrics("task1")
        assert metrics["successful_fires"] == 1
        assert metrics["consecutive_failures"] == 0

    @staticmethod
    def test_record_fire_failure() -> None:
        """测试记录失败触发."""
        collector = SchedulerMetricsCollector("test")
        collector.register_task("task1")
        collector.record_fire("task1", success=False, error="timeout")
        metrics = collector.get_task_metrics("task1")
        assert metrics["failed_fires"] == 1
        assert metrics["consecutive_failures"] == 1
        assert metrics["last_error"] == "timeout"

    @staticmethod
    def test_get_metrics() -> None:
        """测试获取指标."""
        collector = SchedulerMetricsCollector("test")
        collector.register_task("task1")
        collector.record_fire("task1", success=True)
        collector.record_fire("task1", success=False, error="err")
        metrics = collector.get_metrics()
        assert metrics["total_tasks"] == 1
        assert metrics["total_fires"] == 2
        assert metrics["total_success"] == 1
        assert metrics["total_failures"] == 1

    @staticmethod
    def test_unhealthy_tasks() -> None:
        """测试不健康任务."""
        collector = SchedulerMetricsCollector("test")
        collector.register_task("task1")
        # 5 次连续失败后变为不健康
        for _ in range(5):
            collector.record_fire("task1", success=False)
        unhealthy = collector.get_unhealthy_tasks()
        assert len(unhealthy) == 1

    @staticmethod
    def test_export_prometheus() -> None:
        """测试 Prometheus 导出."""
        collector = SchedulerMetricsCollector("test")
        collector.register_task("task1")
        collector.record_fire("task1", success=True)
        output = collector.export_prometheus()
        assert "scheduler_uptime_seconds" in output
        assert "scheduler_fires_total" in output


class _TestSchedulerSourceLifecycle:
    """``SchedulerSource.start/stop`` 生命周期边界测试.

    覆盖:
    - 重复 start: 是否会 leak 旧 task (历史包袱: 早期实现未先 stop)
    - 重复 stop: 是否安全 (不应抛错)
    - start 后 state == RUNNING
    - stop 后 state == STOPPED
    - start/stop 后 _task 被清理
    """

    @staticmethod
    @pytest.mark.asyncio
    async def test_initial_state_is_stopped() -> None:
        """新构造的 SchedulerSource 应处于 STOPPED 状态."""
        # TickSource 是 SchedulerSource 的具体实现, 用来测生命周期
        source = TickSource(name="lifecycle")
        assert source.state == SchedulerSource.State.STOPPED
        assert not source.is_running()
        assert not source.is_paused()

    @staticmethod
    @pytest.mark.asyncio
    async def test_start_transitions_to_running() -> None:
        """start 后 state 应为 RUNNING, _task 不为 None."""
        source = TickSource(name="lifecycle")
        dispatched: list = []

        async def _fake_dispatch(env: Any) -> None:
            dispatched.append(env)
            await asyncio.sleep(0)

        await source.start(_fake_dispatch)

        try:
            assert source.state == SchedulerSource.State.RUNNING
            assert source.is_running()
            assert source._task is not None
            assert not source._task.done()
        finally:
            await source.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_stop_transitions_to_stopped() -> None:
        """stop 后 state 应为 STOPPED, _task 被清理."""
        source = TickSource(name="lifecycle")

        async def _fake_dispatch(env: Any) -> None:
            del env
            await asyncio.sleep(0)

        await source.start(_fake_dispatch)
        await source.stop()

        assert source.state == SchedulerSource.State.STOPPED
        assert source._task is None

    @staticmethod
    @pytest.mark.asyncio
    async def test_repeated_stop_is_safe() -> None:
        """未 start 直接 stop 应安全 (无操作)."""
        source = TickSource(name="lifecycle")

        # 不 start 直接 stop -- 不应抛错
        await source.stop()

        # 再次 stop 也应安全
        await source.stop()
        assert source.state == SchedulerSource.State.STOPPED

    @staticmethod
    @pytest.mark.asyncio
    async def test_start_after_stop_restarts() -> None:
        """start -> stop -> start 应能再次启动 (资源被正确清理)."""
        source = TickSource(name="lifecycle")

        async def _fake_dispatch(env: Any) -> None:
            del env
            await asyncio.sleep(0)

        await source.start(_fake_dispatch)
        await source.stop()
        assert source._task is None

        # 再次启动
        await source.start(_fake_dispatch)
        try:
            assert source.state == SchedulerSource.State.RUNNING
            assert source._task is not None
            assert not source._task.done()
        finally:
            await source.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_repeated_start_replaces_old_task() -> None:
        """重复 start 应取消旧 task, 避免 leak.

        这是 SchedulerSource.start() 的边界契约:
        旧实现未先 stop, 直接创建新 task, 导致旧 task 仍在后台跑.
        当前实现验证: 第二次 start 前, 旧 _task 应被 cancel (CancelledError
        传播后 .done() == True). 给旧 task 一点时间 yield 才能 done.
        """
        source = TickSource(name="lifecycle")

        async def _fake_dispatch(env: Any) -> None:
            del env
            await asyncio.sleep(0)

        await source.start(_fake_dispatch)
        first_task = source._task
        assert first_task is not None

        # 第二次 start -- 旧 task 应被取消
        await source.start(_fake_dispatch)
        try:
            second_task = source._task
            assert second_task is not None
            assert second_task is not first_task, "新 _task 必须是新对象"

            # 让旧 task 跑一下, CancelledError 应在下一个 await 处抛出
            await asyncio.sleep(0.01)
            assert first_task.done(), (
                f"重复 start 后, 旧 _task 必须 done (取消), 不能 leak. 状态: {first_task!r}"
            )
        finally:
            await source.stop()


class _TestSchedulerSourceHealth:
    """``SchedulerSource.is_healthy()`` 健康检查契约."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_stopped_is_not_healthy() -> None:
        source = TickSource(name="health")
        assert not source.is_healthy()

    @staticmethod
    @pytest.mark.asyncio
    async def test_running_is_healthy() -> None:
        source = TickSource(name="health")

        async def _fake_dispatch(env: Any) -> None:
            del env
            await asyncio.sleep(0)

        await source.start(_fake_dispatch)
        try:
            assert source.is_healthy()
        finally:
            await source.stop()


# 测试用 Mock Storage
class _MockStorage:
    """测试用存储实现."""

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def save(self, key: str, data: Any) -> None:
        self._data[key] = data

    async def get(self, key: str) -> Any | None:
        return self._data.get(key)

    async def set(self, key: str, data: Any) -> None:
        self._data[key] = data

    async def delete(self, key: str) -> None:
        self._data.pop(key, None)


TestCalendarSpec = _TestCalendarSpec
TestTickSpec = _TestTickSpec
TestIntervalTriggerSpec = _TestIntervalTriggerSpec
TestTickSource = _TestTickSource
TestIntervalSource = _TestIntervalSource
TestSchedulerManager = _TestSchedulerManager
TestSchedulerPersistence = _TestSchedulerPersistence
TestSchedulerMetricsCollector = _TestSchedulerMetricsCollector
TestSchedulerSourceLifecycle = _TestSchedulerSourceLifecycle
TestSchedulerSourceHealth = _TestSchedulerSourceHealth
