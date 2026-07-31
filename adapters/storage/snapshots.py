# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SnapshotStore — DuckDB 快照层.

设计原则:
- 爬虫层只负责抓取,不做业务逻辑
- 每个快照附带: source(来源)/identity(身份)/fetched_at(抓取时间)
- 业务层只读快照,不直接访问爬虫
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

import duckdb

if TYPE_CHECKING:
    pass

import polars as pl


# 允许的表名字符：字母、数字、下划线，长度 1-128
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
    """生成安全的内部快照表名.

    NOTE: fetched_at 中的 ':' 和 '.' 替换后仍可能产生歧义(同一秒内的两次抓取).
    为避免冲突,使用 fetched_at(替换后) + 短 UUID 后缀.
    """
    ts = fetched_at_iso.replace(":", "-").replace(".", "_")
    suffix = uuid.uuid4().hex[:8]
    safe = f"{table_name}_{ts}_{suffix}"
    return safe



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
            self._con.execute(
                "CREATE TABLE IF NOT EXISTS snapshots (snapshot_name VARCHAR, meta JSON)"
            )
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
            con.execute(
                "INSERT INTO snapshots VALUES (?, ?)",
                [snapshot_name, json.dumps(asdict(meta))],
            )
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
        """加载最新快照.

        Args:
            table_name: 表名.
            source: 可选,限定来源.
            limit: 可选,限制返回行数(仅最终结果裁剪,不影响选取哪条快照).

        Returns:
            (DataFrame, SnapshotMeta) 或 (None, None).
        """
        if limit is not None and limit <= 0:
            raise ValueError(f"limit must be positive, got {limit}")
        _validate_table_name(table_name)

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
            return None, None

        snapshot_name, meta_json = rows[0]
        meta: SnapshotMeta = SnapshotMeta(**json.loads(meta_json))

        # NOTE: snapshot_name 由 _make_snapshot_name 生成并校验,直接插值安全.
        # DuckDB 表名含 '-' 时需要加双引号.
        limit_clause = f" LIMIT {limit}" if limit is not None else ""
        df = con.execute(f'SELECT * FROM "{snapshot_name}"{limit_clause}').pl()

        return df, meta

    def load_range(
        self,
        table_name: str,
        start_iso: str,
        end_iso: str,
        source: str | None = None,
    ) -> list[tuple[pl.DataFrame, SnapshotMeta]]:
        """加载时间范围内的所有快照(按抓取时间 fetched_at 过滤).

        注意: date_from/date_to 是元数据字段,表示数据本身的时间范围,
        当前暂不支持按此字段过滤,仅作记录用途.

        Args:
            table_name: 表名.
            start_iso: 起始 ISO 时间(抓取时间,包含).
            end_iso: 截止 ISO 时间(抓取时间,包含).
            source: 可选,限定来源.

        Returns:
            [(DataFrame, SnapshotMeta), ...].
        """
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
        """List all snapped table names (deduplicated).

        Returns:
            list[str]: List of unique table names.
        """
        con = self._ensure_con()
        rows = con.execute(
            r"""
            SELECT DISTINCT regexp_extract(snapshot_name, '^(.+?)_\d{4}-', 1) as table_name
            FROM snapshots
            WHERE table_name != ''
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
        _validate_table_name(table_name)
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
        return [SnapshotMeta(**json.loads(r[0])) for r in rows]

    def delete_snapshot(self, snapshot_name: str) -> bool:
        """删除指定快照记录及其关联表.

        Args:
            snapshot_name: 快照名（如 "users_2026-07-31T16-18-47_a1b2c3d4"）。

        Returns:
            bool: True 表示删除成功，False 表示快照不存在。
        """
        # snapshot_name 由内部 _make_snapshot_name 生成，但传入参数仍需简单校验
        # 防止误传恶意值：必须是表名格式（字母数字下划线）开头
        if not snapshot_name or " " in snapshot_name or ";" in snapshot_name:
            return False
        con = self._ensure_con()
        # 先检查是否存在
        row = con.execute(
            "SELECT 1 FROM snapshots WHERE snapshot_name = ? LIMIT 1",
            [snapshot_name],
        ).fetchone()
        if row is None:
            return False
        # 删除元数据记录和关联表（在同一事务中）
        try:
            con.execute("BEGIN TRANSACTION")
            con.execute(f'DROP TABLE IF EXISTS "{snapshot_name}"')
            con.execute("DELETE FROM snapshots WHERE snapshot_name = ?", [snapshot_name])
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
        return True

    def close(self) -> None:
        """Close the DuckDB connection."""
        if self._con:
            self._con.close()
            self._con = None

    def __del__(self) -> None:
        """析构函数,确保连接关闭."""
        if self._con is not None:
            self.close()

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
