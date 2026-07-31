# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SnapshotStore — DuckDB 快照层.

设计原则:
- 爬虫层只负责抓取,不做业务逻辑
- 每个快照附带: source(来源)/identity(身份)/fetched_at(抓取时间)
- 业务层只读快照,不直接访问爬虫
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import duckdb

if TYPE_CHECKING:
    import polars as pl

import polars as pl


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

    每个表一个 parquet 文件,快照时间戳作为版本标记.
    """

    def __init__(self, db_path: str = "./data/snapshots.db") -> None:
        """Initialize SnapshotStore.

        Args:
            db_path: Path to DuckDB database file.
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._con: duckdb.DuckDBPyConnection | None = None

    def _ensure_con(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            self._con = duckdb.connect(str(self.db_path))
        return self._con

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
        """保存 DataFrame 快照.

        Args:
            df: 原始 DataFrame.
            table_name: 表名(不含快照时间).
            source: 来源标识(如 "dispatch_api", "report_platform").
            identity: 爬虫身份(如 "main_scheduler", "beijing").
            date_from: 数据起始日期.
            date_to: 数据截止日期.
            extra: 额外元数据.

        Returns:
            SnapshotMeta: 本次快照元数据.
        """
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

        snapshot_name = f"{table_name}_{meta.fetched_at.replace(':', '-').replace('.', '_')}"

        df.with_columns(
            _snapshot_at=pl.lit(meta.fetched_at),
            _source=pl.lit(meta.source),
            _identity=pl.lit(meta.identity),
        ).clone()

        con.execute("CREATE TABLE IF NOT EXISTS snapshots (snapshot_name VARCHAR, meta JSON)")
        con.execute(
            "INSERT INTO snapshots VALUES (?, ?)",
            [snapshot_name, json.dumps(asdict(meta))],
        )

        con.execute(f"CREATE TABLE IF NOT EXISTS {snapshot_name} AS SELECT * FROM df_with_meta")

        return meta

    def load_latest(
        self,
        table_name: str,
        source: str | None = None,
        limit: int | None = None,
    ) -> tuple[pl.DataFrame, SnapshotMeta] | tuple[None, None]:
        """加载最新快照.

        Args:
            table_name: 表名.
            source: 可选,限定来源.
            limit: 可选,限制返回行数.

        Returns:
            (DataFrame, SnapshotMeta) 或 (None, None).
        """
        con = self._ensure_con()

        pattern = f"{table_name}_%"
        if source:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ? AND json_extract_string(meta, '$.source') = ?
                ORDER BY snapshot_name DESC LIMIT 1
                """,
                [pattern, source],
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ?
                ORDER BY snapshot_name DESC LIMIT 1
                """,
                [pattern],
            ).fetchall()

        if not rows:
            return None, None

        snapshot_name, meta_json = rows[0]
        meta: SnapshotMeta = SnapshotMeta(**json.loads(meta_json))

        query = f"SELECT * FROM {snapshot_name}"
        if limit:
            query += f" LIMIT {limit}"
        df = con.execute(query).pl()

        return df, meta

    def load_range(
        self,
        table_name: str,
        start_iso: str,
        end_iso: str,
        source: str | None = None,
    ) -> list[tuple[pl.DataFrame, SnapshotMeta]]:
        """加载时间范围内的所有快照.

        Args:
            table_name: 表名.
            start_iso: 起始 ISO 时间.
            end_iso: 截止 ISO 时间.
            source: 可选,限定来源.

        Returns:
            [(DataFrame, SnapshotMeta), ...].
        """
        con = self._ensure_con()

        pattern = f"{table_name}_%"
        if source:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ?
                  AND json_extract_string(meta, '$.source') = ?
                  AND json_extract_string(meta, '$.fetched_at') BETWEEN ? AND ?
                ORDER BY snapshot_name ASC
                """,
                [pattern, source, start_iso, end_iso],
            ).fetchall()
        else:
            rows = con.execute(
                """
                SELECT snapshot_name, meta FROM snapshots
                WHERE snapshot_name LIKE ?
                  AND json_extract_string(meta, '$.fetched_at') BETWEEN ? AND ?
                ORDER BY snapshot_name ASC
                """,
                [pattern, start_iso, end_iso],
            ).fetchall()

        result: list[tuple[pl.DataFrame, SnapshotMeta]] = []
        for snapshot_name, meta_json in rows:
            meta = SnapshotMeta(**json.loads(meta_json))
            df = con.execute(f"SELECT * FROM {snapshot_name}").pl()
            result.append((df, meta))

        return result

    def list_tables(self) -> list[str]:
        """List all snapped table names (deduplicated).

        Returns:
            list[str]: List of unique table names.
        """
        con = self._ensure_con()
        rows = con.execute(
            """
            SELECT DISTINCT regexp_extract(snapshot_name, '^(.+?)_', 1) as table_name
            FROM snapshots
            ORDER BY table_name
            """
        ).fetchall()
        return [r[0] for r in rows]

    def list_snapshots(self, table_name: str) -> list[SnapshotMeta]:
        """List all snapshots for a table (newest first).

        Args:
            table_name: Table name.

        Returns:
            list[SnapshotMeta]: List of snapshot metadata.
        """
        con = self._ensure_con()
        pattern = f"{table_name}_%"
        rows = con.execute(
            """
            SELECT meta FROM snapshots
            WHERE snapshot_name LIKE ?
            ORDER BY snapshot_name DESC
            """,
            [pattern],
        ).fetchall()
        return [SnapshotMeta(**json.loads(r[0])) for r in rows]

    def close(self) -> None:
        """Close the DuckDB connection."""
        if self._con:
            self._con.close()
            self._con = None

    def __enter__(self) -> Self:
        """Enter context manager.

        Returns:
            Self: The SnapshotStore instance.
        """
        return self

    def __exit__(self, *_: object) -> None:
        """Exit context manager."""
        self.close()


__all__ = ["SnapshotMeta", "SnapshotStore"]
