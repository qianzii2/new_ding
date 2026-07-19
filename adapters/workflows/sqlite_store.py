"""SqliteSagaStore - SQLite 实现(PR-14 单进程生产)。

表结构:
    sagas(
      saga_id TEXT PRIMARY KEY,
      workflow_name TEXT NOT NULL,
      steps_json TEXT NOT NULL,
      updated_at REAL NOT NULL
    )

SQLite 是单文件锁;并发多 worker 部署需切 PG(留作 v9)。
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from adapters.workflows.protocol import SagaStore


class SqliteSagaStore:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # 一次性 CREATE/INDEX 后立即 close,后续每次操作开新 connection
        conn = self._open()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sagas (
                    saga_id TEXT PRIMARY KEY,
                    workflow_name TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_workflow ON sagas(workflow_name)"
            )
            conn.commit()
        finally:
            conn.close()

    def _open(self) -> sqlite3.Connection:
        """开一个新的连接。Windows 上连接不主动 close 会锁文件。"""
        return sqlite3.connect(self._path, isolation_level=None)

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        steps_json = json.dumps(steps, ensure_ascii=False)
        conn = self._open()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO sagas (saga_id, workflow_name, steps_json, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (saga_id, workflow_name, steps_json, time.time()),
            )
        finally:
            conn.close()

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT saga_id, workflow_name, steps_json FROM sagas WHERE saga_id = ?",
                (saga_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        sid, wname, steps_json = row
        return {
            "saga_id": sid,
            "workflow_name": wname,
            "steps": json.loads(steps_json),
        }

    async def list_by_status(self, status: str) -> list[str]:
        conn = self._open()
        try:
            rows = conn.execute(
                "SELECT saga_id, steps_json FROM sagas"
            ).fetchall()
        finally:
            conn.close()
        out: list[str] = []
        for sid, steps_json in rows:
            try:
                steps = json.loads(steps_json)
            except json.JSONDecodeError:
                continue
            if steps and steps[-1].get("status") == status:
                out.append(sid)
        return out


__all__ = ["SqliteSagaStore"]
