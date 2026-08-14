# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Database — 线上数据库查询适配器.

用于查询已存在的业务数据库(如 MySQL/PostgreSQL/Oracle 等).

实现:
    - base.py       : 抽象基类 + Hook 协议
    - errors.py     : 异常类体系
    - metrics.py    : 指标收集器
    - utils.py      : 工具函数(分页、SQL 构建)
    - mysql_impl.py : MySQL 实现
    - postgresql_impl.py: PostgreSQL 实现

用法::

    from adapters.database import MySqlClient, DbMetricsCollector

    # 带指标收集
    metrics = DbMetricsCollector()
    client = MySqlClient(
        host="localhost",
        user="your_db_user",
        password="your_password_here",
        database="your_database",
        metrics=metrics,
    )

    # 查询
    result = await client.query("SELECT * FROM users WHERE id = %s", (1,))

    # 分页
    paged = await client.query_page(
        "SELECT * FROM users",
        None,
        page=1,
        page_size=20,
        count_sql="SELECT COUNT(*) FROM users",
    )

    # 带 Hook
    class MyHook:
        async def before_query(self, sql, params):
            print(f"SQL: {sql}")
            return sql, params

    client.add_hook(MyHook())
"""

from __future__ import annotations

from adapters.database.base import DbClient, DbHook, DbResult, PaginatedResult
from adapters.database.errors import (
    ConstraintViolationError,
    DatabaseNotFoundError,
    DbConnectionError,
    DbError,
    DeadlockError,
    QuerySyntaxError,
    QueryTimeoutError,
    RateLimitError,
    TransactionError,
    TransactionRollbackError,
)
from adapters.database.metrics import (
    DbMetricsCollector,
    DbMetricsConfig,
    create_metrics_collector,
)
from adapters.database.mysql_impl import MySqlClient
from adapters.database.postgresql_impl import PostgreSqlClient
from adapters.database.utils import (
    Pagination,
    build_insert,
    build_update,
    build_upsert,
    paginate,
    sanitize_identifier,
)

__all__ = [
    # 基类
    "DbClient",
    "DbHook",
    "DbResult",
    "PaginatedResult",
    # 异常
    "DbError",
    "DbConnectionError",
    "QueryTimeoutError",
    "QuerySyntaxError",
    "ConstraintViolationError",
    "TransactionError",
    "TransactionRollbackError",
    "DeadlockError",
    "RateLimitError",
    "DatabaseNotFoundError",
    # 实现
    "MySqlClient",
    "PostgreSqlClient",
    # 指标
    "DbMetricsCollector",
    "DbMetricsConfig",
    "create_metrics_collector",
    # 工具
    "Pagination",
    "paginate",
    "build_insert",
    "build_update",
    "build_upsert",
    "sanitize_identifier",
]
