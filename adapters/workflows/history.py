# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaHistory — Saga 执行历史查询服务.

提供丰富的历史查询能力:
- 按 saga_id / workflow_name / 时间范围 查询
- 步骤级历史追踪
- 执行统计聚合

已移除 PyO3/polars 依赖冲突的 corecore Rust 模块，使用 Python fallback。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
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
        # Try to get path from DuckDbSagaStore for direct queries
        self._db_path: Path | None = getattr(store, "_path", None)

    async def _py_fallback_get(self, saga_id: str) -> SagaRecord | None:
        """Fallback: use store.get() directly."""
        row = await self._store.get(saga_id)
        if not row:
            return None
        return self._to_record(row)

    async def _py_fallback_list_workflow(
        self,
        workflow_name: str,
        limit: int,
        *,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """Fallback: iterate all sagas via store's list methods.

        Args:
            workflow_name: 按工作流名过滤.
            limit: 最多返回条数.
            status_filter: 可选, 仅返回 ``status == status_filter`` 的记录.
                注意: 当提供 ``status_filter`` 时, 外层 ``for status in (...)``
                的遍历次序会作为隐含优先级 — "done" 出现在 done list 时
                会先被加入, 但 sort 后仍然按 updated_at DESC 排序, 与顺序无关.
        """
        all_records: list[SagaRecord] = []
        seen_ids: set[str] = set()
        # 当 status_filter 已知时, 只遍历对应的 status bucket, 避免全量扫描.
        # status 列表从 :class:`SagaStatus` 派生 (历史是裸字面量), 避免与
        # orchestrator 出现字面量分叉.
        statuses = (status_filter,) if status_filter else tuple(s.value for s in SagaStatus)
        for status in statuses:
            ids = await self._store.list_by_status(status)
            for sid in ids:
                if sid in seen_ids:
                    continue
                seen_ids.add(sid)
                row = await self._store.get(sid)
                if row and row.get("workflow_name") == workflow_name:
                    rec = self._to_record(row)
                    all_records.append(rec)
                if len(all_records) >= limit * 2:
                    break
            if len(all_records) >= limit * 2:
                break
        # Sort by updated_at DESC (updated_at may be float timestamp or datetime)

        def get_updated_at(r: SagaRecord) -> datetime:
            v = r.updated_at
            return v if isinstance(v, datetime) else datetime.fromtimestamp(float(v), tz=UTC)

        all_records.sort(key=get_updated_at, reverse=True)
        return all_records[:limit]

    def _py_get(self, saga_id: str) -> list[dict[str, Any]]:
        """Python fallback: get saga by id."""
        return self._py_query(
            "SELECT * FROM sagas WHERE saga_id = ? LIMIT 1",
            [saga_id],
        )

    def _py_list_by_workflow(self, workflow_name: str, limit: int) -> list[dict[str, Any]]:
        """Python fallback: list by workflow."""
        return self._py_query(
            "SELECT * FROM sagas WHERE workflow_name = ? ORDER BY updated_at DESC LIMIT ?",
            [workflow_name, limit],
        )

    def _py_list_by_time_range(
        self,
        start_ts: float,
        end_ts: float,
        workflow_name: str | None,
        status: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Python fallback: list by time range."""
        conditions = ["updated_at BETWEEN ? AND ?"]
        params: list[Any] = [start_ts, end_ts]
        if workflow_name:
            conditions.append("workflow_name = ?")
            params.append(workflow_name)
        if status:
            conditions.append("last_status = ?")
            params.append(status)
        where = " AND ".join(conditions)
        params.append(limit)
        return self._py_query(
            f"SELECT * FROM sagas WHERE {where} ORDER BY updated_at DESC LIMIT ?",
            params,
        )

    def _py_query(self, sql: str, params: list[Any]) -> list[dict[str, Any]]:
        """Execute a query against the store's DuckDB path."""
        import duckdb

        if self._db_path is None:
            return []
        con = duckdb.connect(str(self._db_path), read_only=True)
        try:
            rows = con.execute(sql, params).fetchall()
            cols = [d[0] for d in con.description] if con.description else []
            results = []
            for row in rows:
                d = dict(zip(cols, row))
                if "steps_json" in d:
                    d["steps"] = json.loads(d.pop("steps_json"))
                results.append(d)
            return results
        finally:
            con.close()

    def _to_record(self, row: dict[str, Any]) -> SagaRecord:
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
        if self._db_path:
            rows = self._py_get(saga_id)
            if not rows:
                return None
            return self._to_record(rows[0])
        return await self._py_fallback_get(saga_id)

    async def list_by_workflow(
        self,
        workflow_name: str,
        *,
        limit: int = 100,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """按工作流名称查询 Saga 记录."""
        if self._db_path:
            rows = self._py_list_by_workflow(workflow_name, limit + 100)
            records: list[SagaRecord] = []
            for row in rows:
                rec = self._to_record(row)
                if status_filter and rec.status != status_filter:
                    continue
                records.append(rec)
                if len(records) >= limit:
                    break
            return records
        return await self._py_fallback_list_workflow(
            workflow_name, limit, status_filter=status_filter
        )

    async def list_by_time_range(
        self,
        start: datetime,
        end: datetime,
        *,
        workflow_name: str | None = None,
        status_filter: str | None = None,
    ) -> list[SagaRecord]:
        """按时间范围查询 Saga 记录 (Python fallback)."""
        start_ts = start.timestamp()
        end_ts = end.timestamp()
        rows = self._py_list_by_time_range(start_ts, end_ts, workflow_name, status_filter, 10000)
        return [self._to_record(r) for r in rows]

    async def list_running(self) -> list[SagaRecord]:
        """列出所有运行中的 Saga (Python fallback)."""
        rows = self._py_list_by_time_range(0.0, f64_max(), None, SagaStatus.RUNNING.value, 1000)
        return [self._to_record(r) for r in rows]

    async def list_failed(
        self,
        *,
        since: datetime | None = None,
        workflow_name: str | None = None,
    ) -> list[SagaRecord]:
        """列出失败的 Saga (Python fallback)."""
        records: list[SagaRecord] = []
        for status in (
            SagaStatus.FAILED.value,
            SagaStatus.COMPENSATED.value,
            SagaStatus.COMPENSATE_FAILED.value,
        ):
            start_ts = since.timestamp() if since else 0.0
            rows = self._py_list_by_time_range(start_ts, f64_max(), workflow_name, status, 1000)
            for row in rows:
                rec = self._to_record(row)
                if since and rec.updated_at < since:
                    continue
                records.append(rec)
        records.sort(key=lambda r: r.updated_at, reverse=True)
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
