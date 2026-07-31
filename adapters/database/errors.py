# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""数据库操作异常类.

细粒度异常分类, 便于错误处理和调试.
"""

from __future__ import annotations

from typing import Any


class DbError(Exception):
    """数据库操作异常基类.

    Attributes:
        sql: 相关的 SQL 语句(不含敏感参数).
        params: SQL 参数元组.
    """

    def __init__(
        self,
        message: str,
        *,
        sql: str | None = None,
        params: tuple[Any, ...] | None = None,
    ):
        super().__init__(message)
        self.sql = sql
        self.params = params

    def __str__(self) -> str:
        parts = [super().__str__()]
        if self.sql:
            parts.append(f"sql={self.sql[:100]}")
        return " | ".join(parts)


class DbConnectionError(DbError):
    """数据库连接失败 (连接超时/认证失败/网络不可达/SSL 错误)."""


class DbPoolExhaustedError(DbConnectionError):
    """连接池耗尽 (所有连接都在使用中或超时)."""


class QueryTimeoutError(DbError):
    """查询执行超时.

    Attributes:
        timeout: 超时时间(秒).
    """

    def __init__(
        self,
        message: str,
        *,
        timeout: float,
        sql: str | None = None,
        params: tuple[Any, ...] | None = None,
    ):
        super().__init__(message, sql=sql, params=params)
        self.timeout = timeout


class QuerySyntaxError(DbError):
    """SQL 语法错误 (解析失败/表不存在/列不存在)."""


class ConstraintViolationError(DbError):
    """约束违反 (主键冲突/外键约束/唯一索引冲突).

    Attributes:
        constraint_name: 约束名称(如果有).
    """

    def __init__(
        self,
        message: str,
        *,
        constraint_name: str | None = None,
        sql: str | None = None,
        params: tuple[Any, ...] | None = None,
    ):
        super().__init__(message, sql=sql, params=params)
        self.constraint_name = constraint_name


class TransactionError(DbError):
    """事务执行错误 (提交失败/回滚失败/嵌套事务错误)."""


class TransactionRollbackError(TransactionError):
    """事务回滚异常 (需要补偿操作时失败)."""


class DeadlockError(DbError):
    """死锁检测 (事务间资源竞争, 建议重试)."""


class RateLimitError(DbError):
    """数据库速率限制 (连接数超限/查询频率超限).

    Attributes:
        retry_after: 重试等待时间(秒).
    """

    def __init__(
        self,
        message: str,
        *,
        retry_after: float | None = None,
        sql: str | None = None,
        params: tuple[Any, ...] | None = None,
    ):
        super().__init__(message, sql=sql, params=params)
        self.retry_after = retry_after


class DatabaseNotFoundError(DbError):
    """数据库/Schema 不存在."""
