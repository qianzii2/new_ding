# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""调度指标收集.

收集和暴露调度器运行时指标,用于监控和告警:
- 触发次数(成功/失败)
- 触发延迟
- 任务状态分布
- 历史趋势

不依赖外部监控库,纯 Python 实现.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


@dataclass
class TriggerMetrics:
    """单任务指标."""

    task_id: str
    total_fires: int = 0
    successful_fires: int = 0
    failed_fires: int = 0
    last_fired_at: datetime | None = None
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_error: str | None = None
    consecutive_failures: int = 0
    max_consecutive_failures: int = 0

    # 延迟追踪
    _last_trigger_time: float = field(default=time.time, repr=False)

    @property
    def success_rate(self) -> float:
        """成功率."""
        if self.total_fires == 0:
            return 0.0
        return self.successful_fires / self.total_fires

    @property
    def avg_trigger_latency_ms(self) -> float:
        """平均触发延迟(毫秒).

        注意:当前为占位实现,始终返回 0.0。
        如需实现,应在 record_fire 时记录触发时间戳,
        在调度层面计算预期时间与实际触发时间的差值。
        """
        return 0.0  # 简化实现

    @property
    def is_healthy(self) -> bool:
        """是否健康(连续失败 < 5)."""
        return self.consecutive_failures < 5


@dataclass
class SchedulerMetrics:
    """调度器整体指标."""

    source_name: str
    state: str = "stopped"
    total_tasks: int = 0
    running_tasks: int = 0
    paused_tasks: int = 0
    total_fires: int = 0
    total_success: int = 0
    total_failures: int = 0
    uptime_seconds: float = 0.0
    started_at: datetime | None = None

    @property
    def success_rate(self) -> float:
        """全局成功率."""
        if self.total_fires == 0:
            return 0.0
        return self.total_success / self.total_fires


class SchedulerMetricsCollector:
    """调度指标收集器.

    示例::

        collector = SchedulerMetricsCollector("my_scheduler")

        # 注册任务指标
        collector.register_task("heartbeat")
        collector.register_task("daily_report")

        # 记录触发结果
        collector.record_fire("heartbeat", success=True)
        collector.record_fire("daily_report", success=False, error="timeout")

        # 获取指标
        metrics = collector.get_metrics()
        task_metrics = collector.get_task_metrics("heartbeat")

        # 暴露给监控系统
        collector.export_prometheus()
    """

    def __init__(
        self,
        source_name: str,
        *,
        max_history: int = 1000,
    ) -> None:
        """Initialize SchedulerMetricsCollector.

        Args:
            source_name: 数据源名称.
            max_history: 最大历史记录数.
        """
        self._source_name = source_name
        self._max_history = max_history
        self._tasks: dict[str, TriggerMetrics] = {}
        self._lock = asyncio.Lock()
        self._started_at: datetime | None = None
        self._total_fires = 0
        self._total_success = 0
        self._total_failures = 0
        self._state = "stopped"

    @property
    def source_name(self) -> str:
        """数据源名称."""
        return self._source_name

    def register_task(self, task_id: str) -> None:
        """注册任务指标.

        Args:
            task_id: 任务 ID.
        """
        if task_id not in self._tasks:
            self._tasks[task_id] = TriggerMetrics(task_id=task_id)
            logger.debug("任务已注册到指标收集器 | task_id=%s", task_id)

    def unregister_task(self, task_id: str) -> None:
        """取消注册任务.

        Args:
            task_id: 任务 ID.
        """
        self._tasks.pop(task_id, None)

    def record_fire(
        self,
        task_id: str,
        success: bool,
        error: str | None = None,
    ) -> None:
        """记录触发结果.

        Args:
            task_id: 任务 ID.
            success: 是否成功.
            error: 错误信息.
        """
        now = datetime.now(tz=UTC)

        # 确保任务已注册
        if task_id not in self._tasks:
            self.register_task(task_id)

        metrics = self._tasks[task_id]
        metrics.total_fires += 1
        metrics.last_fired_at = now

        if success:
            metrics.successful_fires += 1
            metrics.last_success_at = now
            metrics.consecutive_failures = 0
            self._total_success += 1
        else:
            metrics.failed_fires += 1
            metrics.last_failure_at = now
            metrics.last_error = error
            metrics.consecutive_failures += 1
            metrics.max_consecutive_failures = max(
                metrics.max_consecutive_failures,
                metrics.consecutive_failures,
            )
            self._total_failures += 1

        self._total_fires += 1

    def record_skipped(self, task_id: str, reason: str) -> None:
        """记录跳过触发.

        Args:
            task_id: 任务 ID.
            reason: 跳过原因.
        """
        logger.debug("触发跳过 | task_id=%s | reason=%s", task_id, reason)

    def set_state(self, state: str) -> None:
        """设置调度器状态.

        Args:
            state: 状态字符串.
        """
        if state == "running" and self._started_at is None:
            self._started_at = datetime.now(tz=UTC)
        self._state = state

    def get_metrics(self) -> dict[str, Any]:
        """获取整体指标.

        Returns:
            dict[str, Any]: 指标字典.
        """
        uptime = 0.0
        if self._started_at:
            uptime = (datetime.now(tz=UTC) - self._started_at).total_seconds()

        return {
            "source_name": self._source_name,
            "state": self._state,
            "total_tasks": len(self._tasks),
            "healthy_tasks": sum(1 for t in self._tasks.values() if t.is_healthy),
            "unhealthy_tasks": sum(1 for t in self._tasks.values() if not t.is_healthy),
            "total_fires": self._total_fires,
            "total_success": self._total_success,
            "total_failures": self._total_failures,
            "success_rate": (
                self._total_success / self._total_fires
                if self._total_fires > 0
                else 0.0
            ),
            "uptime_seconds": uptime,
            "started_at": self._started_at.isoformat() if self._started_at else None,
        }

    def get_task_metrics(self, task_id: str) -> dict[str, Any] | None:
        """获取指定任务指标.

        Args:
            task_id: 任务 ID.

        Returns:
            dict[str, Any] | None: 任务指标.
        """
        metrics = self._tasks.get(task_id)
        if metrics is None:
            return None

        return {
            "task_id": metrics.task_id,
            "total_fires": metrics.total_fires,
            "successful_fires": metrics.successful_fires,
            "failed_fires": metrics.failed_fires,
            "success_rate": metrics.success_rate,
            "last_fired_at": (
                metrics.last_fired_at.isoformat() if metrics.last_fired_at else None
            ),
            "last_success_at": (
                metrics.last_success_at.isoformat() if metrics.last_success_at else None
            ),
            "last_failure_at": (
                metrics.last_failure_at.isoformat() if metrics.last_failure_at else None
            ),
            "last_error": metrics.last_error,
            "consecutive_failures": metrics.consecutive_failures,
            "is_healthy": metrics.is_healthy,
        }

    def get_all_task_metrics(self) -> list[dict[str, Any]]:
        """获取所有任务指标.

        Returns:
            list[dict[str, Any]]: 任务指标列表.
        """
        return [
            self.get_task_metrics(task_id)
            for task_id in self._tasks
            if self.get_task_metrics(task_id) is not None
        ]

    def get_unhealthy_tasks(self) -> list[dict[str, Any]]:
        """获取不健康任务列表.

        Returns:
            list[dict[str, Any]]: 不健康任务及其失败信息.
        """
        return [
            {"task_id": task_id, **self.get_task_metrics(task_id)}
            for task_id, metrics in self._tasks.items()
            if not metrics.is_healthy
        ]

    def export_prometheus(self) -> str:
        """导出 Prometheus 格式指标.

        Returns:
            str: Prometheus 格式文本.
        """
        lines: list[str] = []

        # 调度器级别指标
        metrics = self.get_metrics()
        lines.append(f'# HELP scheduler_uptime_seconds Scheduler uptime')
        lines.append(f'# TYPE scheduler_uptime_seconds gauge')
        lines.append(f'scheduler_uptime_seconds{{source="{self._source_name}"}} {metrics["uptime_seconds"]:.2f}')

        lines.append(f'# HELP scheduler_tasks_total Total number of tasks')
        lines.append(f'# TYPE scheduler_tasks_total gauge')
        lines.append(f'scheduler_tasks_total{{source="{self._source_name}"}} {metrics["total_tasks"]}')

        lines.append(f'# HELP scheduler_fires_total Total number of fires')
        lines.append(f'# TYPE scheduler_fires_total counter')
        lines.append(f'scheduler_fires_total{{source="{self._source_name}"}} {metrics["total_fires"]}')

        lines.append(f'# HELP scheduler_fires_success_total Successful fires')
        lines.append(f'# TYPE scheduler_fires_success_total counter')
        lines.append(f'scheduler_fires_success_total{{source="{self._source_name}"}} {metrics["total_success"]}')

        lines.append(f'# HELP scheduler_fires_failure_total Failed fires')
        lines.append(f'# TYPE scheduler_fires_failure_total counter')
        lines.append(f'scheduler_fires_failure_total{{source="{self._source_name}"}} {metrics["total_failures"]}')

        # 任务级别指标
        for task_id, task_metrics in self._tasks.items():
            lines.append(f'# HELP scheduler_task_fires_total Task fire count')
            lines.append(f'# TYPE scheduler_task_fires_total counter')
            lines.append(
                f'scheduler_task_fires_total{{source="{self._source_name}",task="{task_id}"}} {task_metrics.total_fires}'
            )

            lines.append(f'# HELP scheduler_task_consecutive_failures Consecutive failures')
            lines.append(f'# TYPE scheduler_task_consecutive_failures gauge')
            lines.append(
                f'scheduler_task_consecutive_failures{{source="{self._source_name}",task="{task_id}"}} {task_metrics.consecutive_failures}'
            )

        return "\n".join(lines)


__all__ = ["SchedulerMetrics", "SchedulerMetricsCollector", "TriggerMetrics"]
