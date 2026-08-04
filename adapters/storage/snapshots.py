"""SnapshotStore - DuckDB 快照层 (Python fallback).

已移除 PyO3/polars 依赖冲突的 corecore Rust 模块。
所有 IO 走 Python + duckdb 实现。
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Self

import duckdb
import polars as pl

_VALID_TABLE_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,127}$")


class InvalidTableNameError(ValueError):
    """表名不合法时抛出."""


def _validate_table_name(table_name: str) -> None:
    """校验表名合法性,不符合则抛出."""
    if not _VALID_TABLE_NAME_RE.match(table_name):
        raise InvalidTableNameError(
            f"table_name 只能包含字母、数字、下划线,不能以数字开头: {table_name!r}"
        )


def _make_snapshot_name(table_name: str, fetched_at_iso: str) -> str:
    """生成安全的内部快照表名."""
    ts = fetched_at_iso.replace(":", "-").replace(".", "_")
    suffix = uuid.uuid4().hex[:8]
    return f"{table_name}_{ts}_{suffix}"


@dataclass
class SnapshotMeta:
    """快照元数据."""

    source: str
    table_name: str
    identity: str
    fetched_at: str = field(default_factory=lambda: datetime.now().isoformat())
    date_from: str | None = None
    date_to: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class SnapshotStore:
    """DuckDB 快照存储.

    每个表一个独立 snapshot 表,快照时间戳作为版本标记.
    所有 IO 走 Python + duckdb。
    """

    def __init__(self, db_path: str = "./data/snapshots.db") -> None:
        """Initialize SnapshotStore."""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con: duckdb.DuckDBPyConnection | None = None

    def _ensure_con(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            self._con = duckdb.connect(str(self.db_path))
            self._con.execute(
                "CREATE TABLE IF NOT EXISTS snapshots (snapshot_name VARCHAR, meta VARCHAR)"
            )
        return self._con

    def _save_meta(self, snapshot_name: str, meta: SnapshotMeta) -> None:
        """保存快照元数据."""
        con = self._ensure_con()
        meta_json = json.dumps(asdict(meta), ensure_ascii=False)
        con.execute(
            "INSERT INTO snapshots VALUES (?, ?)",
            [snapshot_name, meta_json],
        )

    def _load_latest(self, table_name: str, source: str | None) -> tuple[pl.DataFrame, str] | None:
        """加载最新快照 (返回 DataFrame, meta_json)."""
        con = self._ensure_con()
        pattern = f"{table_name}_%"
        if source:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ? AND json_extract_string(meta, '$.source') = ?
                ORDER BY json_extract_string(meta, '$.fetched_at') DESC LIMIT 1
                """,
                [pattern, source],
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ?
                ORDER BY json_extract_string(meta, '$.fetched_at') DESC LIMIT 1
                """,
                [pattern],
            ).fetchall()
        if not rows:
            return None
        snapshot_name, meta_json = rows[0]
        df = con.execute(f'SELECT * FROM "{snapshot_name}"').pl()
        return df, meta_json

    def _list_tables(self) -> list[str]:
        """列出所有快照表名 (去重)."""
        con = self._ensure_con()
        rows = con.execute(
            """
            SELECT snapshot_name FROM snapshots ORDER BY snapshot_name
            """
        ).fetchall()
        # 在 Python 端提取 table_name（_T后是时间戳，到末尾的hex为止）
        import re
        result: set[str] = set()
        for (snapshot_name,) in rows:
            match = re.match(r"^(.+?)_\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}_\d+_[a-f0-9]+$", snapshot_name)
            if match:
                result.add(match.group(1))
        return sorted(result)

    def _list_snapshots(self, table_name: str) -> list[str]:
        """列出指定表的所有快照元数据 JSON."""
        con = self._ensure_con()
        pattern = f"{table_name}_%"
        rows = con.execute(
            """
            SELECT meta FROM snapshots
            WHERE snapshot_name LIKE ?
            ORDER BY json_extract_string(meta, '$.fetched_at') DESC
            """,
            [pattern],
        ).fetchall()
        return [r[0] for r in rows]

    def _delete_snapshot(self, snapshot_name: str) -> bool:
        """删除快照记录及其关联表."""
        con = self._ensure_con()
        rows = con.execute(
            "SELECT 1 FROM snapshots WHERE snapshot_name = ?", [snapshot_name]
        ).fetchall()
        if not rows:
            return False
        try:
            con.execute(f'DROP TABLE IF EXISTS "{snapshot_name}"')
        except Exception:
            pass
        con.execute("DELETE FROM snapshots WHERE snapshot_name = ?", [snapshot_name])
        return True

    def save(
        self,
        df: pl.DataFrame,
        table_name: str,
        source: str,
        identity: str,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> SnapshotMeta:
        """保存 DataFrame 快照."""
        _validate_table_name(table_name)
        meta = SnapshotMeta(
            source=source,
            table_name=table_name,
            identity=identity,
            fetched_at=datetime.now().isoformat(),
            date_from=date_from,
            date_to=date_to,
            extra=extra or {},
        )

        con = self._ensure_con()
        snapshot_name = _make_snapshot_name(table_name, meta.fetched_at)

        df_with_meta = df.with_columns(
            _snapshot_at=pl.lit(meta.fetched_at),
            _source=pl.lit(meta.source),
            _identity=pl.lit(meta.identity),
        )

        try:
            con.execute("BEGIN TRANSACTION")
            self._save_meta(snapshot_name, meta)
            (con.from_arrow(df_with_meta.to_arrow())
                .set_alias(snapshot_name)
                .create(snapshot_name))
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise

        return meta

    def load_latest(
        self,
        table_name: str,
        source: str | None = None,
        limit: int | None = None,
    ) -> tuple[pl.DataFrame, SnapshotMeta] | tuple[None, None]:
        """加载最新快照."""
        if limit is not None and limit <= 0:
            raise ValueError(f"limit must be positive, got {limit}")
        _validate_table_name(table_name)

        result = self._load_latest(table_name, source)
        if result is None:
            return None, None
        df, meta_json = result
        meta = SnapshotMeta(**json.loads(meta_json))

        # 应用 limit（如果指定）。_load_latest 已加载完整 df，需要切片
        if limit is not None and df is not None:
            if hasattr(df, "head"):
                df = df.head(limit)
            elif hasattr(df, "__getitem__"):
                df = df[:limit]

        if df is None or (hasattr(df, "is_empty") and df.is_empty()):
            snapshot_name = self._find_snapshot_name(table_name, source)
            if snapshot_name is None:
                return None, None
            con = self._ensure_con()
            limit_clause = f" LIMIT {limit}" if limit is not None else ""
            df = con.execute(f'SELECT * FROM "{snapshot_name}"{limit_clause}').pl()

        return df, meta

    def _find_snapshot_name(self, table_name: str, source: str | None) -> str | None:
        con = self._ensure_con()
        pattern = f"{table_name}_%"
        if source:
            rows = con.execute(
                """
                SELECT snapshot_name FROM snapshots
                WHERE snapshot_name LIKE ? AND json_extract_string(meta, '$.source') = ?
                ORDER BY json_extract_string(meta, '$.fetched_at') DESC LIMIT 1
                """,
                [pattern, source],
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT snapshot_name FROM snapshots
                WHERE snapshot_name LIKE ?
                ORDER BY json_extract_string(meta, '$.fetched_at') DESC LIMIT 1
                """,
                [pattern],
            ).fetchall()
        return rows[0][0] if rows else None

    def load_range(
        self,
        table_name: str,
        start_iso: str,
        end_iso: str,
        source: str | None = None,
    ) -> list[tuple[pl.DataFrame, SnapshotMeta]]:
        """加载时间范围内的所有快照."""
        _validate_table_name(table_name)
        con = self._ensure_con()
        pattern = f"{table_name}_%"
        if source:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ?
                  AND json_extract_string(meta, '$.source') = ?
                  AND json_extract_string(meta, '$.fetched_at') BETWEEN ? AND ?
                ORDER BY json_extract_string(meta, '$.fetched_at') ASC
                """,
                [pattern, source, start_iso, end_iso],
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ?
                  AND json_extract_string(meta, '$.fetched_at') BETWEEN ? AND ?
                ORDER BY json_extract_string(meta, '$.fetched_at') ASC
                """,
                [pattern, start_iso, end_iso],
            ).fetchall()

        result: list[tuple[pl.DataFrame, SnapshotMeta]] = []
        for snapshot_name, meta_json in rows:
            meta = SnapshotMeta(**json.loads(meta_json))
            df = con.execute(f'SELECT * FROM "{snapshot_name}"').pl()
            result.append((df, meta))
        return result

    def list_tables(self) -> list[str]:
        """List all snapped table names (deduplicated)."""
        return self._list_tables()

    def list_snapshots(self, table_name: str) -> list[SnapshotMeta]:
        """List all snapshots for a table (newest first)."""
        _validate_table_name(table_name)
        metas = self._list_snapshots(table_name)
        return [SnapshotMeta(**json.loads(m)) for m in metas]

    def delete_snapshot(self, snapshot_name: str) -> bool:
        """删除指定快照记录及其关联表."""
        return self._delete_snapshot(snapshot_name)

    def close(self) -> None:
        if self._con:
            self._con.close()
            self._con = None

    def __del__(self) -> None:
        if self._con is not None:
            self.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


__all__ = ["InvalidTableNameError", "SnapshotMeta", "SnapshotStore"]
