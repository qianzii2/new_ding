# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DuckDbSagaStore - DuckDB 实现(多 worker 并发生产)..

DuckDB 特性:
    - 单文件嵌入式数据库,无服务端依赖
    - 支持真正的并发读写(多个 worker 同时写入)
    - 列式存储,批量读取性能优秀

表结构:
    sagas(
        saga_id      VARCHAR PRIMARY KEY,
        workflow_name VARCHAR NOT NULL,
        steps_json   VARCHAR NOT NULL,
        updated_at   DOUBLE NOT NULL
    )

迁移说明(PR-14 SQLite -> DuckDB):
    DuckDB 和 SQLite 字段完全兼容,但写入语义不同:
    - SQLite: INSERT OR REPLACE 原子完成
    - DuckDB: 需要 DELETE + INSERT 两步,或用 MERGE
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import duckdb


class _DuckDbSagaStore:
    """基于 DuckDB 的 Saga 持久化存储,支持多 worker 并发."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._con = duckdb.connect(str(self._path))
        self._con.execute(
            """
            CREATE TABLE IF NOT EXISTS sagas (
                saga_id      VARCHAR PRIMARY KEY,
                workflow_name VARCHAR NOT NULL,
                steps_json   VARCHAR NOT NULL,
                updated_at   DOUBLE NOT NULL
            )
            """,
        )

    def close(self) -> None:
        """关闭连接."""
        self._con.close()

    @staticmethod
    def _serialize(steps: list[dict[str, Any]]) -> str:
        return json.dumps(steps, ensure_ascii=False)

    @staticmethod
    def _deserialize(raw: str) -> list[dict[str, Any]]:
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
        steps_json = self._serialize(steps)
        ts = time.time()
        self._con.execute(
            """
            MERGE INTO sagas AS target
            USING (
                SELECT ? AS saga_id, ? AS workflow_name,
                       ? AS steps_json, ? AS updated_at
            ) AS source
            ON target.saga_id = source.saga_id
            WHEN MATCHED THEN UPDATE SET
                workflow_name = source.workflow_name,
                steps_json    = source.steps_json,
                updated_at    = source.updated_at
            WHEN NOT MATCHED THEN INSERT
                (saga_id, workflow_name, steps_json, updated_at)
                VALUES
                (source.saga_id, source.workflow_name,
                 source.steps_json, source.updated_at)
            """,
            [saga_id, workflow_name, steps_json, ts],
        )

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        """获取 Saga 状态.

        Args:
            saga_id: Saga ID.

        Returns:
            dict[str, Any] | None: Saga 状态字典,不存在返回 None.
        """
        rows = self._con.execute(
            "SELECT saga_id, workflow_name, steps_json FROM sagas WHERE saga_id = ?",
            [saga_id],
        ).fetchall()
        if not rows:
            return None
        sid, wname, steps_json = rows[0]
        return {
            "saga_id": sid,
            "workflow_name": wname,
            "steps": self._deserialize(steps_json),
        }

    async def list_by_status(self, status: str) -> list[str]:
        """返回当前最末 step status == status 的 saga_id 列表.

        Args:
            status: 要匹配的状态.

        Returns:
            list[str]: 匹配的 saga_id 列表.
        """
        rows = self._con.execute(
            "SELECT saga_id, steps_json FROM sagas",
        ).fetchall()
        out: list[str] = []
        for sid, steps_json in rows:
            try:
                steps = self._deserialize(steps_json)
            except json.JSONDecodeError:
                continue
            if steps and steps[-1].get("status") == status:
                out.append(sid)
        return out


DuckDbSagaStore = _DuckDbSagaStore


__all__ = ["DuckDbSagaStore"]
