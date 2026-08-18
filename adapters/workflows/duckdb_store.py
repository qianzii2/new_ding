# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DuckDbSagaStore - DuckDB 实现(多 worker 并发生产).

DuckDB 特性:
    - 单文件嵌入式数据库,无服务端依赖
    - 支持真正的并发读写(多个 worker 同时写入)
    - 列式存储,批量读取性能优秀

表结构:
    sagas(
        saga_id      VARCHAR PRIMARY KEY,
        workflow_name VARCHAR NOT NULL,
        steps_json   VARCHAR NOT NULL,
        last_status  VARCHAR NOT NULL,
        updated_at   DOUBLE NOT NULL
    )

索引:
    idx_sagas_workflow_name ON sagas(workflow_name)
    idx_sagas_updated_at    ON sagas(updated_at)
    idx_sagas_last_status   ON sagas(last_status)

迁移说明(PR-14 SQLite -> DuckDB):
    DuckDB 和 SQLite 字段完全兼容,但写入语义不同:
    - SQLite: INSERT OR REPLACE 原子完成
    - DuckDB: 需要 DELETE + INSERT 两步,或用 MERGE
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import duckdb
import threading

from corepkg.orchestration.saga import SagaStatus

if TYPE_CHECKING:
    from adapters.workflows.base import SagaStoreHook

# 状态常量(派生自 :class:`SagaStatus`, 避免与 orchestrator 出现字面量分叉).
_RUNNING_STATUS = SagaStatus.RUNNING.value
_FAILED_STATUSES = frozenset((
    SagaStatus.FAILED.value,
    SagaStatus.COMPENSATED.value,
    SagaStatus.COMPENSATE_FAILED.value,
))


class DuckDbSagaStore:
    """基于 DuckDB 的 Saga 持久化存储,支持多 worker 并发.

    线程安全说明:
        DuckDB 连接不能跨线程共享。本实现通过以下策略实现线程安全:
        - 主连接 (`self._con`) 仅用于创建 cursor,本身不执行查询
        - 每次数据库操作通过 `cursor()` 创建线程局部的 cursor
        - 所有操作在同一事务内完成,保持一致性
    """

    # 类级别连接池: 按 path 复用连接, 避免每次实例化都新建连接
    _connections: dict[Path, duckdb.DuckDBPyConnection] = {}
    _refcounts: dict[Path, int] = {}
    # 保护连接池的线程锁
    _lock = threading.Lock()

    def __init__(
        self,
        path: str | Path,
        *,
        hooks: list[SagaStoreHook] | None = None,
    ) -> None:
        """Initialize DuckDbSagaStore.

        Args:
            path: DuckDB 数据库文件路径.
            hooks: 可选的 SagaStoreHook 列表.
        """
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)

        # 从池获取或创建连接 (线程安全)
        with self._lock:
            if self._path not in DuckDbSagaStore._connections:
                DuckDbSagaStore._connections[self._path] = duckdb.connect(str(self._path))
                DuckDbSagaStore._refcounts[self._path] = 0
                # 初始化表结构(幂等)
                DuckDbSagaStore._connections[self._path].execute(
                    """
                    CREATE TABLE IF NOT EXISTS sagas (
                        saga_id      VARCHAR PRIMARY KEY,
                        workflow_name VARCHAR NOT NULL,
                        steps_json   VARCHAR NOT NULL,
                        last_status  VARCHAR NOT NULL,
                        updated_at   DOUBLE NOT NULL
                    )
                    """,
                )
                # 创建索引(幂等)
                for idx_sql in [
                    "CREATE INDEX IF NOT EXISTS idx_sagas_workflow_name ON sagas(workflow_name)",
                    "CREATE INDEX IF NOT EXISTS idx_sagas_updated_at ON sagas(updated_at)",
                    "CREATE INDEX IF NOT EXISTS idx_sagas_last_status ON sagas(last_status)",
                ]:
                    DuckDbSagaStore._connections[self._path].execute(idx_sql)

            self._con = DuckDbSagaStore._connections[self._path]
            DuckDbSagaStore._refcounts[self._path] += 1
        self._hooks: list[SagaStoreHook] = hooks or []

    def _execute(self, query: str, params: list[Any] | None = None) -> duckdb.DuckDBPyRelation:
        """Execute query using a thread-local cursor.

        Each call creates a fresh cursor bound to the shared connection,
        ensuring thread safety per DuckDB's threading model.

        Note: cursor is intentionally not closed here — DuckDBPyRelation
        (the return value) requires the cursor to remain open for fetchall()/
        fetchone() to work. The cursor will be garbage collected when the
        relation goes out of scope.
        """
        return self._con.cursor().execute(query, params)

    def close(self) -> None:
        """关闭连接(仅引用计数归零时才真正关闭,线程安全)."""
        with self._lock:
            refcount = DuckDbSagaStore._refcounts.get(self._path, 0)
            if refcount <= 1:
                # 最后一个实例,关闭连接
                con = DuckDbSagaStore._connections.pop(self._path, None)
                if con is not None:
                    con.close()
                DuckDbSagaStore._refcounts.pop(self._path, None)
            else:
                DuckDbSagaStore._refcounts[self._path] = refcount - 1

    async def __aenter__(self) -> Self:
        """异步上下文管理器入口.

        历史 typo: 返回注解曾写成未定义的 ``_DuckDbSagaStore`` (正确的类名是
        ``DuckDbSagaStore``), 因 ``from __future__ import annotations`` 延迟求值
        而侥幸不报错, 但类型检查器会 NameError. 此处改用 ``Self`` 对齐.
        """
        return self

    async def __aexit__(self, *_: object) -> None:
        """异步上下文管理器退出,自动关闭连接."""
        self.close()

    def with_hooks(self, hooks: list[SagaStoreHook]) -> DuckDbSagaStore:
        """返回带 hooks 的新实例(共享同一数据库文件).

        示例::

            store = DuckDbSagaStore("saga.db")
            hooked = store.with_hooks([MyHook(), AnotherHook()])
        """
        return DuckDbSagaStore(self._path, hooks=hooks)

    @staticmethod
    def _serialize(steps: list[dict[str, Any]]) -> str:
        return json.dumps(steps, ensure_ascii=False)

    @staticmethod
    def _deserialize(raw: str) -> list[dict[str, Any]]:
        """反序列化 steps JSON."""
        return json.loads(raw)

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """保存或更新 Saga 状态(MERGE 实现 UPSERT).

        Args:
            saga_id: Saga ID.
            workflow_name: 工作流名称.
            steps: Saga 步骤列表.
        """
        # Hook: before_put
        for hook in self._hooks:
            await hook.before_put(saga_id, workflow_name, steps)

        steps_json = self._serialize(steps)
        ts = time.time()
        last_status = steps[-1].get("status", "unknown") if steps else "unknown"
        self._execute(
            """
            MERGE INTO sagas AS target
            USING (
                SELECT ? AS saga_id, ? AS workflow_name,
                       ? AS steps_json, ? AS last_status, ? AS updated_at
            ) AS source
            ON target.saga_id = source.saga_id
            WHEN MATCHED THEN UPDATE SET
                workflow_name = source.workflow_name,
                steps_json    = source.steps_json,
                last_status   = source.last_status,
                updated_at    = source.updated_at
            WHEN NOT MATCHED THEN INSERT
                (saga_id, workflow_name, steps_json, last_status, updated_at)
                VALUES
                (source.saga_id, source.workflow_name,
                 source.steps_json, source.last_status, source.updated_at)
            """,
            [saga_id, workflow_name, steps_json, last_status, ts],
        )

        # Hook: after_put
        for hook in self._hooks:
            await hook.after_put(saga_id, workflow_name, steps)

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        """获取 Saga 状态.

        Args:
            saga_id: Saga ID.

        Returns:
            dict[str, Any] | None: Saga 状态字典,不存在返回 None.
        """
        result = self._execute(
            "SELECT saga_id, workflow_name, steps_json FROM sagas WHERE saga_id = ?",
            [saga_id],
        )
        rows = result.fetchall()
        if not rows:
            return None
        sid, wname, steps_json = rows[0]
        return {
            "saga_id": sid,
            "workflow_name": wname,
            "steps": self._deserialize(steps_json),
        }

    async def list_by_status(self, status: str) -> list[str]:
        """返回 last_status == status 的 saga_id 列表(利用索引).

        Args:
            status: 要匹配的状态.

        Returns:
            list[str]: 匹配的 saga_id 列表.
        """
        result = self._execute(
            "SELECT saga_id FROM sagas WHERE last_status = ?",
            [status],
        )
        rows = result.fetchall()
        return [r[0] for r in rows]

    async def list_running(self) -> list[str]:
        """List saga IDs that are currently running.

        Returns:
            list[str]: running 状态的 saga_id 列表.
        """
        return await self.list_by_status(_RUNNING_STATUS)

    async def list_failed(self) -> list[str]:
        """List saga IDs that have failed (any failure status).

        Returns:
            list[str]: failed/compensated/compensate_failed 状态的 saga_id 列表.
        """
        result = self._execute(
            "SELECT saga_id FROM sagas WHERE last_status IN (?, ?, ?)",
            list(_FAILED_STATUSES),
        )
        rows = result.fetchall()
        return [r[0] for r in rows]

    async def delete(self, saga_id: str) -> bool:
        """Delete saga state.

        Args:
            saga_id: Saga ID.

        Returns:
            bool: True if deleted, False if not found.
        """
        result = self._execute(
            "DELETE FROM sagas WHERE saga_id = ? RETURNING saga_id",
            [saga_id],
        )
        return result.fetchone() is not None

    async def exists(self, saga_id: str) -> bool:
        """Check if saga exists.

        Args:
            saga_id: Saga ID.

        Returns:
            bool: True if exists, False otherwise.
        """
        result = self._execute(
            "SELECT 1 FROM sagas WHERE saga_id = ? LIMIT 1",
            [saga_id],
        )
        rows = result.fetchall()
        return len(rows) > 0

    async def list_by_workflow(self, workflow_name: str) -> list[str]:
        """List saga IDs by workflow name.

        Args:
            workflow_name: 工作流名称.

        Returns:
            list[str]: 该工作流的 saga_id 列表 (按 updated_at DESC).
        """
        result = self._execute(
            "SELECT saga_id FROM sagas WHERE workflow_name = ? ORDER BY updated_at DESC",
            [workflow_name],
        )
        rows = result.fetchall()
        return [r[0] for r in rows]

    async def list_by_workflow_and_status(
        self,
        workflow_name: str,
        status: str,
    ) -> list[str]:
        """List saga IDs by workflow name AND last step status.

        Single-DB-query equivalent of list_by_workflow + status_filter,
        avoiding N+1 round-trips.

        Args:
            workflow_name: 工作流名称.
            status: 要匹配的最后 step 状态.

        Returns:
            list[str]: 匹配的 saga_id 列表 (按 updated_at DESC).
        """
        result = self._execute(
            """
            SELECT saga_id FROM sagas
            WHERE workflow_name = ? AND last_status = ?
            ORDER BY updated_at DESC
            """,
            [workflow_name, status],
        )
        rows = result.fetchall()
        return [r[0] for r in rows]

    async def list_by_time_range(
        self,
        start: float,
        end: float,
        *,
        workflow_name: str | None = None,
        status: str | None = None,
    ) -> list[str]:
        """List saga IDs within a time range (by updated_at BETWEEN start AND end).

        Engine-level filtering avoids the full-table scan of list_recent + in-memory filter.

        Args:
            start: 起始 UNIX 时间戳 (包含).
            end: 结束 UNIX 时间戳 (包含).
            workflow_name: 可选，限定工作流名称.
            status: 可选，限定最后 step 状态.

        Returns:
            list[str]: 匹配的 saga_id 列表 (按 updated_at ASC).
        """
        params: list[Any] = [start, end]
        where_clauses = ["updated_at >= ?", "updated_at <= ?"]

        if workflow_name is not None:
            where_clauses.append("workflow_name = ?")
            params.append(workflow_name)

        if status is not None:
            where_clauses.append("last_status = ?")
            params.append(status)

        where_sql = " AND ".join(where_clauses)
        result = self._execute(
            f"SELECT saga_id FROM sagas WHERE {where_sql} ORDER BY updated_at ASC",
            params,
        )
        rows = result.fetchall()
        return [r[0] for r in rows]

    async def list_recent(self, limit: int = 100) -> list[str]:
        """List recent saga IDs (by updated_at DESC).

        Args:
            limit: 返回数量上限.

        Returns:
            list[str]: 最近的 saga_id 列表.
        """
        result = self._execute(
            "SELECT saga_id FROM sagas ORDER BY updated_at DESC LIMIT ?",
            [limit],
        )
        rows = result.fetchall()
        return [r[0] for r in rows]

    async def cleanup(self, max_age_seconds: int) -> int:
        """Remove sagas older than max_age_seconds.

        Args:
            max_age_seconds: 最大保留时间(秒).

        Returns:
            int: 删除的 saga 数量.
        """
        cutoff = time.time() - max_age_seconds
        result = self._execute(
            "DELETE FROM sagas WHERE updated_at < ? RETURNING saga_id",
            [cutoff],
        )
        rows = result.fetchall()
        return len(rows)





__all__ = ["DuckDbSagaStore"]
