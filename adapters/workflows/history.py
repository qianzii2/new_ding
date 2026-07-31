# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaHistory — Saga 执行历史查询服务.

提供丰富的历史查询能力:
- 按 saga_id / workflow_name / 时间范围 查询
- 步骤级历史追踪
- 执行统计聚合
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from adapters.workflows.base import SagaStore

logger = get_logger(__name__)


# -----------------------------------------------------------------------------
# 数据结构
# -----------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class SagaRecord:
    """单条 Saga 执行记录."""

    saga_id: str
    workflow_name: str
    steps: list[dict[str, Any]]
    updated_at: datetime = field(default_factory=lambda: datetime.now(tz=UTC))

    @property
    def last_step(self) -> dict[str, Any] | None:
        """最后一个 step."""
        return self.steps[-1] if self.steps else None

    @property
    def status(self) -> str | None:
        """当前状态 (最后一个 step 的 status)."""
        step = self.last_step
        return step.get("status") if step else None

    @property
    def is_running(self) -> bool:
        """是否运行中."""
        return self.status == "running"

    @property
    def is_done(self) -> bool:
        """是否正常完成."""
        return self.status == "done"

    @property
    def is_failed(self) -> bool:
        """是否失败或已补偿."""
        return self.status in ("failed", "compensated", "compensate_failed")


@dataclass(frozen=True, kw_only=True)
class StepRecord:
    """单个步骤的详细记录."""

    saga_id: str
    step_name: str
    status: str
    error: str | None = None
    result: Any = None


@dataclass
class SagaStats:
    """Saga 统计聚合."""

    workflow_name: str
    total_count: int = 0
    done_count: int = 0
    failed_count: int = 0
    running_count: int = 0
    avg_duration_seconds: float | None = None
    success_rate: float = 0.0


# -----------------------------------------------------------------------------
# SagaHistory
# -----------------------------------------------------------------------------


class SagaHistory:
    """Saga 执行历史查询服务.

    示例::

        history = SagaHistory(store=my_saga_store)

        # 查询单条
        record = await history.get("saga-123")
        if record and record.is_failed:
            logger.error("Saga %s failed: %s", record.saga_id, record.last_step.get("error"))

        # 查询工作流历史
        recent = await history.list_by_workflow("order_process", limit=50)

        # 时间范围查询
        yesterday = datetime.now(tz=UTC) - timedelta(days=1)
        recent_failures = await history.list_by_time_range(
            start=yesterday,
            end=datetime.now(tz=UTC),
            status_filter="failed",
        )

        # 统计聚合
        stats = await history.get_stats("order_process")
        logger.info("Success rate: %.1f%%", stats.success_rate * 100)
    """

    def __init__(self, store: SagaStore) -> None:
        """Initialize SagaHistory.

        Args:
            store: SagaStore 实例.
        """
        self._store = store

    async def get(self, saga_id: str) -> SagaRecord | None:
        """获取单条 Saga 记录.

        Args:
            saga_id: Saga ID.

        Returns:
            SagaRecord | None: 记录不存在返回 None.
        """
        data = await self._store.get(saga_id)
        if data is None:
            return None

        return self._deserialize(data)

    async def list_by_workflow(
        self,
        workflow_name: str,
        *,
        limit: int = 100,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """按工作流名称查询 Saga 记录.

        Args:
            workflow_name: 工作流名称.
            limit: 返回数量上限.
            status_filter: 可选，限定最后 step 的 status.

        Returns:
            list[SagaRecord]: 匹配的记录列表 (按 updated_at DESC).
        """
        if status_filter:
            saga_ids = await self._store.list_by_workflow_and_status(
                workflow_name, status_filter
            )
        else:
            saga_ids = await self._store.list_by_workflow(workflow_name)

        saga_ids = saga_ids[:limit]

        records: list[SagaRecord] = []
        for sid in saga_ids:
            record = await self.get(sid)
            if record:
                records.append(record)

        return records

    async def list_by_time_range(
        self,
        start: datetime,
        end: datetime,
        *,
        workflow_name: str | None = None,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """按时间范围查询 Saga 记录.

        Args:
            start: 起始时间 (包含).
            end: 结束时间 (包含).
            workflow_name: 可选，限定工作流名称.
            status_filter: 可选，限定最后 step 的 status.

        Returns:
            list[SagaRecord]: 匹配的记录列表 (按 updated_at ASC).
        """
        start_ts = start.timestamp()
        end_ts = end.timestamp()

        saga_ids = await self._store.list_by_time_range(
            start_ts,
            end_ts,
            workflow_name=workflow_name,
            status=status_filter,
        )

        records: list[SagaRecord] = []
        for sid in saga_ids:
            record = await self.get(sid)
            if record:
                records.append(record)

        return records

    async def list_running(self) -> list[SagaRecord]:
        """列出所有运行中的 Saga.

        Returns:
            list[SagaRecord]: 运行中的 Saga 列表.
        """
        saga_ids = await self._store.list_running()
        records: list[SagaRecord] = []
        for sid in saga_ids:
            record = await self.get(sid)
            if record:
                records.append(record)
        return records

    async def list_failed(
        self,
        *,
        since: datetime | None = None,
        workflow_name: str | None = None,
    ) -> list[SagaRecord]:
        """列出失败的 Saga (failed / compensated / compensate_failed).

        Args:
            since: 可选，只看此时间之后的.
            workflow_name: 可选，限定工作流名称.

        Returns:
            list[SagaRecord]: 失败的 Saga 列表 (按 updated_at DESC).
        """
        saga_ids = await self._store.list_failed()

        records: list[SagaRecord] = []
        for sid in saga_ids:
            record = await self.get(sid)
            if not record:
                continue

            # 时间过滤
            if since and record.updated_at < since:
                continue

            # 工作流过滤
            if workflow_name and record.workflow_name != workflow_name:
                continue

            records.append(record)

        return sorted(records, key=lambda r: r.updated_at, reverse=True)

    async def get_step_history(self, saga_id: str) -> list[StepRecord]:
        """获取 Saga 的步骤级历史.

        Args:
            saga_id: Saga ID.

        Returns:
            list[StepRecord]: 步骤记录列表.
        """
        record = await self.get(saga_id)
        if not record:
            return []

        return [
            StepRecord(
                saga_id=saga_id,
                step_name=step.get("name", ""),
                status=step.get("status", "unknown"),
                error=step.get("error"),
                result=step.get("result"),
            )
            for step in record.steps
        ]

    async def get_stats(
        self,
        workflow_name: str,
        *,
        since: datetime | None = None,
    ) -> SagaStats:
        """获取工作流的执行统计.

        Args:
            workflow_name: 工作流名称.
            since: 可选，只统计此时间之后的.

        Returns:
            SagaStats: 统计聚合.
        """
        records = await self.list_by_workflow(workflow_name, limit=10000)

        # 时间过滤
        if since:
            records = [r for r in records if r.updated_at >= since]

        total = len(records)
        done = sum(1 for r in records if r.is_done)
        failed = sum(1 for r in records if r.is_failed)
        running = sum(1 for r in records if r.is_running)

        success_rate = done / total if total > 0 else 0.0

        return SagaStats(
            workflow_name=workflow_name,
            total_count=total,
            done_count=done,
            failed_count=failed,
            running_count=running,
            success_rate=success_rate,
        )

    # -------------------------------------------------------------------------
    # 内部方法
    # -------------------------------------------------------------------------

    def _deserialize(self, data: dict[str, Any]) -> SagaRecord:
        """反序列化 Saga 数据."""
        updated_at: datetime
        raw_updated = data.get("updated_at")
        if isinstance(raw_updated, datetime):
            updated_at = raw_updated
        elif isinstance(raw_updated, (int, float)):
            updated_at = datetime.fromtimestamp(raw_updated, tz=UTC)
        else:
            updated_at = datetime.now(tz=UTC)

        return SagaRecord(
            saga_id=data["saga_id"],
            workflow_name=data["workflow_name"],
            steps=data.get("steps", []),
            updated_at=updated_at,
        )


__all__ = [
    "SagaHistory",
    "SagaRecord",
    "SagaStats",
    "StepRecord",
]
