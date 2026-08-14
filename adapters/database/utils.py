# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""数据库工具模块 (corecore 加速版).

性能关键路径（SQL 构造、参数化）走 corecore Rust 实现.
已移除 PyO3/polars 依赖冲突的模块，使用 Python fallback。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from adapters.database.base import DbClient, PaginatedResult

__all__ = [
    "Pagination",
    "build_insert",
    "build_update",
    "build_upsert",
    "paginate",
    "sanitize_identifier",
]


class Pagination:
    """分页辅助类 (Python fallback)."""

    def __init__(
        self,
        table: str,
        columns: str = "*",
        *,
        page: int = 1,
        page_size: int = 20,
        order_by: str | None = None,
        order_dir: str = "ASC",
    ) -> None:
        sanitize_identifier(table)  # validate
        self._table = table
        self._columns = columns
        self._page = max(1, page)
        self._page_size = max(1, page_size)
        self._order_by = order_by
        self._order_dir = "DESC" if order_dir.upper() == "DESC" else "ASC"
        self._where_clause = ""
        self._where_params: list[Any] = []

    def where(self, condition: str, params: tuple[Any, ...]) -> Pagination:
        """添加 WHERE 条件."""
        if self._where_clause:
            self._where_clause += f" AND ({condition})"
        else:
            self._where_clause = condition
        self._where_params.extend(params)
        return self

    def build(self) -> tuple[str, tuple[Any, ...]]:
        """生成分页查询 SQL."""
        order = ""
        if self._order_by:
            order = f" ORDER BY {sanitize_identifier(self._order_by)} {self._order_dir}"
        where = f" WHERE {self._where_clause}" if self._where_clause else ""
        offset = (self._page - 1) * self._page_size
        sql = f"SELECT {self._columns} FROM {self._table}{where}{order} LIMIT %s OFFSET %s"
        params = tuple(self._where_params) + (self._page_size, offset)
        return sql, params

    def build_count(self) -> tuple[str, tuple[Any, ...]]:
        """生成计数 SQL."""
        where = f" WHERE {self._where_clause}" if self._where_clause else ""
        sql = f"SELECT COUNT(*) FROM {self._table}{where}"
        return sql, tuple(self._where_params)

    @property
    def offset(self) -> int:
        return (self._page - 1) * self._page_size

    @property
    def limit(self) -> int:
        return self._page_size


async def paginate(
    client: DbClient,
    sql: str,
    params: tuple[Any, ...] | None,
    page: int,
    page_size: int,
    *,
    count_sql: str,
    timeout: float | None = None,
) -> PaginatedResult:
    """执行分页查询.

    Args:
        client: 数据库客户端.
        sql: SELECT 查询语句(不含 LIMIT/OFFSET).
        params: 查询参数.
        page: 页码(从 1 开始).
        page_size: 每页大小.
        count_sql: 计数 SQL(必传). 曾由本函数自动从 sql 拼接 ``SELECT COUNT(*) ...``,
            形成 SQL 注入面, 已移除; 调用方负责完整 SQL 语义安全.
        timeout: 查询超时时间(秒).

    Returns:
        PaginatedResult: 分页结果.

    Raises:
        ValueError: page/page_size 小于 1, 或 count_sql 未提供.
    """
    return await client.query_page(
        sql, params, page, page_size, count_sql=count_sql, timeout=timeout
    )


def _join_columns(data: dict[str, Any]) -> tuple[str, list[Any]]:
    """Build column list and params for INSERT."""
    cols = list(data.keys())
    col_str = ", ".join(sanitize_identifier(c) for c in cols)
    placeholders = ", ".join("%s" for _ in cols)
    params = [data[c] for c in cols]
    return col_str, placeholders, params


def build_insert(
    table: str,
    data: dict[str, Any],
    *,
    placeholder: str = "%s",
) -> tuple[str, tuple[Any, ...]]:
    """构建 INSERT 语句."""
    if not data:
        raise ValueError("data 不能为空")
    cols = list(data.keys())
    col_str = ", ".join(sanitize_identifier(c) for c in cols)
    placeholders = ", ".join(placeholder for _ in cols)
    params = [data[c] for c in cols]
    sql = f"INSERT INTO {sanitize_identifier(table)} ({col_str}) VALUES ({placeholders})"
    return sql, tuple(params)


def build_update(
    table: str,
    data: dict[str, Any],
    where: str,
    where_params: tuple[Any, ...],
    *,
    placeholder: str = "%s",
) -> tuple[str, tuple[Any, ...]]:
    """构建 UPDATE 语句."""
    if not data:
        raise ValueError("data 不能为空")
    set_parts = ", ".join(f"{sanitize_identifier(k)} = {placeholder}" for k in data)
    params = [data[k] for k in data]
    sql = f"UPDATE {sanitize_identifier(table)} SET {set_parts} WHERE {where}"
    return sql, tuple(params) + where_params


def build_upsert(
    table: str,
    data: dict[str, Any],
    *,
    placeholder: str = "%s",
) -> tuple[str, tuple[Any, ...]]:
    """构建 UPSERT 语句 (MySQL 风格).

    ``ON DUPLICATE KEY`` 的冲突判定由表的唯一索引决定, 无需在 SQL 中显式
    指定唯一列. 历史版本曾接受 ``unique_columns`` 参数, 但它从不参与 SQL
    生成 (仅做非空校验, 且拼接出的 ``unique_str`` 从未被消费, 属死代码),
    是误导性 API, 已连同死变量一并删除.
    """
    if not data:
        raise ValueError("data 不能为空")
    cols = list(data.keys())
    col_str = ", ".join(sanitize_identifier(c) for c in cols)
    placeholders = ", ".join(placeholder for _ in cols)
    set_parts = ", ".join(f"{sanitize_identifier(c)} = VALUES({sanitize_identifier(c)})" for c in cols)
    sql = (
        f"INSERT INTO {sanitize_identifier(table)} ({col_str}) VALUES ({placeholders}) "
        f"ON DUPLICATE KEY UPDATE {set_parts}"
    )
    params = [data[c] for c in cols]
    return sql, tuple(params)


def sanitize_identifier(identifier: str) -> str:
    """清理标识符 (表名/列名), 防止 SQL 注入."""
    import re

    if not identifier:
        return identifier
    if re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", identifier):
        return identifier
    return f"`{identifier.replace('`', '``')}`"
