# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaHistory — Saga 执行历史查询服务.

提供丰富的历史查询能力:
- 按 saga_id / workflow_name / 时间范围 查询
- 步骤级历史追踪
- 执行统计聚合

所有查询统一走 SagaStore 接口, 不再直接戳 DuckDB 文件路径。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from corepkg.orchestration.saga import SagaStatus
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from adapters.workflows.base import SagaStore

logger = get_logger(__name__)


def f64_max() -> float:
    """JavaScript Number.MAX_SAFE_INTEGER 类似的最大可表示 UNIX 时间戳."""
    return 8.64e15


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
        return self.status == SagaStatus.RUNNING.value

    @property
    def is_done(self) -> bool:
        """是否正常完成."""
        return self.status == SagaStatus.DONE.value

    @property
    def is_failed(self) -> bool:
        """是否失败或已补偿."""
        return self.status in (
            SagaStatus.FAILED.value,
            SagaStatus.COMPENSATED.value,
            SagaStatus.COMPENSATE_FAILED.value,
        )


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

    所有查询统一走 SagaStore 接口, 不再直接戳 DuckDB 文件路径 (历史曾有两套
    查询路径: _py_* 直连 DuckDB 与 _py_fallback_* 走 store 接口, 现已统一).
    """

    def __init__(self, store: SagaStore) -> None:
        self._store = store

    @staticmethod
    def _to_record(row: dict[str, Any]) -> SagaRecord:
        """Convert a db row dict to SagaRecord."""
        updated_at_raw = row.get("updated_at")
        if isinstance(updated_at_raw, (int, float)):
            updated_at = datetime.fromtimestamp(float(updated_at_raw), tz=UTC)
        elif isinstance(updated_at_raw, datetime):
            updated_at = updated_at_raw
        else:
            updated_at = datetime.now(tz=UTC)
        return SagaRecord(
            saga_id=row["saga_id"],
            workflow_name=row["workflow_name"],
            steps=list(row.get("steps") or []),
            updated_at=updated_at,
        )

    async def get(self, saga_id: str) -> SagaRecord | None:
        """获取单条 Saga 记录."""
        row = await self._store.get(saga_id)
        if not row:
            return None
        return self._to_record(row)

    async def list_by_workflow(
        self,
        workflow_name: str,
        *,
        limit: int = 100,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """按工作流名称查询 Saga 记录."""
        if status_filter:
            ids = await self._store.list_by_workflow_and_status(workflow_name, status_filter)
        else:
            ids = await self._store.list_by_workflow(workflow_name)
        records: list[SagaRecord] = []
        for sid in ids[:limit]:
            row = await self._store.get(sid)
            if row:
                records.append(self._to_record(row))
        return records

    async def list_by_time_range(
        self,
        start: datetime,
        end: datetime,
        *,
        workflow_name: str | None = None,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """按时间范围查询 Saga 记录."""
        start_ts = start.timestamp()
        end_ts = end.timestamp()
        ids = await self._store.list_by_time_range(
            start_ts, end_ts, workflow_name=workflow_name, status=status_filter,
        )
        records: list[SagaRecord] = []
        for sid in ids[:10000]:
            row = await self._store.get(sid)
            if row:
                records.append(self._to_record(row))
        return records

    async def list_running(self) -> list[SagaRecord]:
        """列出所有运行中的 Saga."""
        ids = await self._store.list_by_status(SagaStatus.RUNNING.value)
        return await self._fetch_records(ids[:1000])

    async def list_failed(
        self,
        *,
        since: datetime | None = None,
        workflow_name: str | None = None,
    ) -> list[SagaRecord]:
        """列出失败的 Saga."""
        records: list[SagaRecord] = []
        for status in (
            SagaStatus.FAILED.value,
            SagaStatus.COMPENSATED.value,
            SagaStatus.COMPENSATE_FAILED.value,
        ):
            if workflow_name:
                ids = await self._store.list_by_workflow_and_status(workflow_name, status)
            else:
                ids = await self._store.list_by_status(status)
            for sid in ids[:1000]:
                row = await self._store.get(sid)
                if row:
                    rec = self._to_record(row)
                    if since and rec.updated_at < since:
                        continue
                    records.append(rec)
        records.sort(key=lambda r: r.updated_at, reverse=True)
        return records

    async def _fetch_records(self, ids: list[str]) -> list[SagaRecord]:
        """批量获取 Saga 记录."""
        records: list[SagaRecord] = []
        for sid in ids:
            row = await self._store.get(sid)
            if row:
                records.append(self._to_record(row))
        return records

    async def get_step_history(self, saga_id: str) -> list[StepRecord]:
        """获取 Saga 的步骤级历史."""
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
        """获取工作流的执行统计."""
        records = await self.list_by_workflow(workflow_name, limit=10000)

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


__all__ = [
    "SagaHistory",
    "SagaRecord",
    "SagaStats",
    "StepRecord",
]