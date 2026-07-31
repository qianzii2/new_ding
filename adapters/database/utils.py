# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""数据库工具模块.

提供常用的数据库辅助功能.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from adapters.database.base import DbClient, PaginatedResult


# =============================================================================
# 分页工具
# =============================================================================


class Pagination:
    """分页辅助类.

    用于生成分页相关的 SQL 和参数.

    用法::

        pg = Pagination(table="users", page=2, page_size=20)
        pg.where("status = %s", ("active",))
        pg.where("age > %s", (18,))
        sql, params = pg.build()

        # 生成: SELECT * FROM users WHERE status = %s AND age > %s LIMIT 20 OFFSET 20
    """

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
        """Initialize Pagination.

        Args:
            table: 表名.
            columns: 列名,默认为 *.
            page: 页码(从 1 开始).
            page_size: 每页大小.
            order_by: 排序列名.
            order_dir: 排序方向, ASC 或 DESC.
        """
        if page < 1:
            msg = f"page 必须 >= 1, 实际为 {page}"
            raise ValueError(msg)
        if page_size < 1:
            msg = f"page_size 必须 >= 1, 实际为 {page_size}"
            raise ValueError(msg)

        self._table = table
        self._columns = columns
        self._page = page
        self._page_size = page_size
        self._order_by = order_by
        self._order_dir = order_dir.upper() if order_dir else "ASC"
        self._wheres: list[tuple[str, tuple[Any, ...]]] = []
        self._params: list[Any] = []

    def where(self, condition: str, params: tuple[Any, ...]) -> Pagination:
        """添加 WHERE 条件.

        Args:
            condition: WHERE 条件(不含 WHERE 关键字).
            params: 条件参数.

        Returns:
            self, 支持链式调用.
        """
        self._wheres.append((condition, params))
        return self

    def build(self) -> tuple[str, tuple[Any, ...]]:
        """生成分页查询 SQL.

        Returns:
            (sql, params) 元组.
        """
        parts = [f"SELECT {self._columns} FROM {self._table}"]
        query_params: list[Any] = []

        for i, (condition, cond_params) in enumerate(self._wheres):
            if i == 0:
                parts.append(f"WHERE {condition}")
            else:
                parts.append(f"AND {condition}")
            query_params.extend(cond_params)

        if self._order_by:
            dir_str = self._order_dir if self._order_dir in ("ASC", "DESC") else "ASC"
            parts.append(f"ORDER BY {self._order_by} {dir_str}")

        offset = (self._page - 1) * self._page_size
        parts.append(f"LIMIT {self._page_size} OFFSET {offset}")

        sql = " ".join(parts)
        return sql, tuple(query_params)

    def build_count(self) -> tuple[str, tuple[Any, ...]]:
        """生成计数 SQL.

        Returns:
            (count_sql, params) 元组.
        """
        parts = [f"SELECT COUNT(*) AS _cnt FROM {self._table}"]
        count_params: list[Any] = []

        for i, (condition, cond_params) in enumerate(self._wheres):
            if i == 0:
                parts.append(f"WHERE {condition}")
            else:
                parts.append(f"AND {condition}")
            count_params.extend(cond_params)

        sql = " ".join(parts)
        return sql, tuple(count_params)

    @property
    def offset(self) -> int:
        """返回 OFFSET 值."""
        return (self._page - 1) * self._page_size

    @property
    def limit(self) -> int:
        """返回 LIMIT 值."""
        return self._page_size


async def paginate(
    client: DbClient,
    sql: str,
    params: tuple[Any, ...] | None,
    page: int,
    page_size: int,
    *,
    timeout: float | None = None,
) -> PaginatedResult:
    """执行分页查询.

    Args:
        client: 数据库客户端.
        sql: SELECT 查询语句(不含 LIMIT/OFFSET).
        params: 查询参数.
        page: 页码(从 1 开始).
        page_size: 每页大小.
        timeout: 查询超时时间(秒).

    Returns:
        PaginatedResult: 分页结果.
    """
    return await client.query_page(sql, params, page, page_size, timeout=timeout)


# =============================================================================
# SQL 构建辅助
# =============================================================================


def build_insert(
    table: str,
    data: dict[str, Any],
    *,
    placeholder: str = "%s",
) -> tuple[str, tuple[Any, ...]]:
    """构建 INSERT 语句.

    Args:
        table: 表名.
        data: 要插入的字段字典.
        placeholder: 参数占位符.

    Returns:
        (sql, params) 元组.
    """
    if not data:
        msg = "data 不能为空"
        raise ValueError(msg)

    columns = ", ".join(f"`{k}`" for k in data)
    placeholders = ", ".join(placeholder for _ in data)
    sql = f"INSERT INTO `{table}` ({columns}) VALUES ({placeholders})"
    return sql, tuple(data.values())


def build_update(
    table: str,
    data: dict[str, Any],
    where: str,
    where_params: tuple[Any, ...],
    *,
    placeholder: str = "%s",
) -> tuple[str, tuple[Any, ...]]:
    """构建 UPDATE 语句.

    Args:
        table: 表名.
        data: 要更新的字段字典.
        where: WHERE 条件(不含 WHERE).
        where_params: WHERE 参数.
        placeholder: 参数占位符.

    Returns:
        (sql, params) 元组.
    """
    if not data:
        msg = "data 不能为空"
        raise ValueError(msg)

    set_parts = ", ".join(f"`{k}` = {placeholder}" for k in data)
    sql = f"UPDATE `{table}` SET {set_parts} WHERE {where}"
    params = tuple(data.values()) + where_params
    return sql, params


def build_upsert(
    table: str,
    data: dict[str, Any],
    unique_columns: list[str],
    *,
    placeholder: str = "%s",
) -> tuple[str, tuple[Any, ...]]:
    """构建 UPSERT 语句(MySQL/MariaDB 风格).

    Args:
        table: 表名.
        data: 要插入/更新的字段字典.
        unique_columns: 唯一约束列(用于 ON DUPLICATE KEY).
        placeholder: 参数占位符.

    Returns:
        (sql, params) 元组.
    """
    if not data:
        msg = "data 不能为空"
        raise ValueError(msg)
    if not unique_columns:
        msg = "unique_columns 不能为空"
        raise ValueError(msg)

    columns = ", ".join(f"`{k}`" for k in data)
    placeholders = ", ".join(placeholder for _ in data)
    sql = f"INSERT INTO `{table}` ({columns}) VALUES ({placeholders})"

    update_parts = ", ".join(f"`{k}` = {placeholder}" for k in data)
    sql += f" ON DUPLICATE KEY UPDATE {update_parts}"

    params = tuple(data.values()) + tuple(data.values())
    return sql, params


# =============================================================================
# 安全工具
# =============================================================================


def sanitize_identifier(identifier: str) -> str:
    """清理标识符(表名/列名),防止 SQL 注入.

    只允许字母、数字、下划线,且不能以数字开头.

    Args:
        identifier: 标识符.

    Returns:
        清理后的标识符.

    Raises:
        ValueError: 标识符无效.
    """
    import re

    if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", identifier):
        msg = f"无效的标识符: {identifier!r}"
        raise ValueError(msg)
    return identifier


__all__ = [
    "Pagination",
    "build_insert",
    "build_update",
    "build_upsert",
    "paginate",
    "sanitize_identifier",
]
