# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PostgreSQL 数据库实现.

用法::

    from adapters.database import PostgreSqlClient

    client = PostgreSqlClient(
        host="localhost",
        port=5432,
        user="your_db_user",
        password="your_password_here",
        database="your_database",
    )
    result = await client.query("SELECT * FROM users WHERE id = %s", (1,))
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING, Any, override

from adapters.database.base import DbClient, DbResult
from adapters.database.errors import (
    ConstraintViolationError,
    DbConnectionError,
    QuerySyntaxError,
    QueryTimeoutError,
)
from adapters.database.metrics import DbMetricsCollector

if TYPE_CHECKING:
    import asyncpg


# corecore 加速: SQL 结果集 → Polars DataFrame (Python fallback)


class PostgreSqlClient(DbClient):
    """PostgreSQL 异步客户端.

    需要安装: pip install asyncpg
    """

    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        database: str,
        *,
        port: int = 5432,
        pool_size: int = 10,
        min_pool_size: int = 1,
        command_timeout: float = 30.0,
        max_queries: int = 50000,
        max_inactive_connection_lifetime: float = 300.0,
        hooks: list[Any] | None = None,
        metrics: DbMetricsCollector | None = None,
    ) -> None:
        """Initialize PostgreSqlClient.

        Args:
            host: PostgreSQL server host.
            user: PostgreSQL username.
            password: PostgreSQL password.
            database: Database name.
            port: PostgreSQL server port, defaults to 5432.
            pool_size: Connection pool size, defaults to 10.
            min_pool_size: Minimum pool size, defaults to 1.
            command_timeout: Default query timeout in seconds, defaults to 30.0.
            max_queries: Max queries per connection before reconnect.
            max_inactive_connection_lifetime: Seconds before closing inactive connections.
            hooks: 可选的钩子列表.
            metrics: 可选的指标收集器.

        Raises:
            RuntimeError: If asyncpg is not installed.
        """
        try:
            import asyncpg  # ruff: ignore[unused-import]
        except ImportError:
            msg = "PostgreSqlClient 需要安装 asyncpg: pip install asyncpg"
            raise RuntimeError(msg) from None

        super().__init__(hooks=hooks, metrics=metrics)

        self._host = host
        self._port = port
        self._user = user
        self._password = password
        self._database = database
        self._pool_size = pool_size
        self._min_pool_size = min_pool_size
        self._command_timeout = command_timeout
        self._max_queries = max_queries
        self._max_inactive_connection_lifetime = max_inactive_connection_lifetime
        self._pool: asyncpg.Pool | None = None
        self._in_tx: bool = False
        self._tx_conn: asyncpg.Connection | None = None

    async def _ensure_pool(self) -> asyncpg.Pool:
        """Ensure connection pool is created."""
        import asyncpg

        if self._pool is None:
            self._pool = await asyncpg.create_pool(
                host=self._host,
                port=self._port,
                user=self._user,
                password=self._password,
                database=self._database,
                min_size=self._min_pool_size,
                max_size=self._pool_size,
                command_timeout=self._command_timeout,
                max_queries=self._max_queries,
                max_inactive_connection_lifetime=self._max_inactive_connection_lifetime,
            )
            if self._metrics:
                self._metrics.set_pool_size(self._pool.get_size())  # type: ignore[attr-defined]
        return self._pool

    def _map_error(self, exc: Exception, sql: str, params: Any) -> Exception:
        """Map asyncpg errors to DbError types."""
        import asyncpg

        if isinstance(exc, asyncpg.InvalidCatalogNameError):
            from adapters.database.errors import DatabaseNotFoundError
            return DatabaseNotFoundError(str(exc), sql=sql, params=params)
        if isinstance(exc, asyncpg.PostgresConnectionError):
            return DbConnectionError(str(exc), sql=sql, params=params)
        if isinstance(exc, asyncpg.PostgresSyntaxError):
            return QuerySyntaxError(str(exc), sql=sql, params=params)
        if isinstance(exc, asyncpg.UndefinedTableError):
            return QuerySyntaxError(f"表不存在: {exc}", sql=sql, params=params)
        if isinstance(exc, asyncpg.UndefinedColumnError):
            return QuerySyntaxError(f"列不存在: {exc}", sql=sql, params=params)
        if isinstance(exc, asyncpg.UniqueViolationError):
            constraint = getattr(exc, "constraint_name", None)
            return ConstraintViolationError(str(exc), constraint_name=constraint, sql=sql, params=params)
        if isinstance(exc, asyncpg.CheckViolationError):
            return ConstraintViolationError(str(exc), sql=sql, params=params)
        if isinstance(exc, asyncpg.ForeignKeyViolationError):
            return ConstraintViolationError(str(exc), sql=sql, params=params)
        if isinstance(exc, asyncio.TimeoutError):
            return QueryTimeoutError(str(exc), timeout=self._command_timeout, sql=sql, params=params)

        return exc

    @override
    async def query(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> DbResult:
        """Execute a SELECT query and return results."""
        sql, params = await self._run_hooks_before(sql, params)

        start_time = time.monotonic()
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as conn:
                if self._metrics:
                    acquire_start = time.monotonic()
                    self._metrics.record_connection_acquired(duration=time.monotonic() - acquire_start)

                timeout_val = timeout or self._command_timeout
                rows = await asyncio.wait_for(
                    conn.fetch(sql, *params) if params else conn.fetch(sql),
                    timeout=timeout_val,
                )
                columns = [desc.name for desc in rows[0].get_attributes()] if rows else []

                # corecore 加速: asyncpg.Record 转 list 后走 zero-copy (Python fallback)
                import polars as _pl
                rows_list = [list(r) for r in rows]
                df = _pl.DataFrame(rows_list, schema=dict.fromkeys(columns, _pl.Unknown))
                result = DbResult.from_polars(df, columns)

        except Exception as exc:
            mapped = self._map_error(exc, sql, params)
            await self._run_hooks_error(sql, params, mapped)
            raise mapped from exc

        duration = time.monotonic() - start_time
        if self._metrics:
            self._metrics.record_query(
                duration=duration,
                rows=len(result.rows),
                success=True,
                labels={"db": self._database, "operation": "select"},
            )

        return await self._run_hooks_after(sql, params, result)

    @override
    async def execute(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> int:
        """Execute an INSERT/UPDATE/DELETE and return row count.

        方案 (b): after_query 钩子链返回 DbResult, 从 affected_rows 提取 int 返.
        理由: 基类 DbClient.execute() 契约要求 -> int, 不可破坏.
        """
        sql, params = await self._run_hooks_before(sql, params)

        start_time = time.monotonic()
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as conn:
                if self._metrics:
                    acquire_start = time.monotonic()
                    self._metrics.record_connection_acquired(duration=time.monotonic() - acquire_start)

                timeout_val = timeout or self._command_timeout
                result = await asyncio.wait_for(
                    conn.execute(sql, *params) if params else conn.execute(sql),
                    timeout=timeout_val,
                )
                affected = int(result.split()[-1]) if result else 0

        except Exception as exc:
            mapped = self._map_error(exc, sql, params)
            await self._run_hooks_error(sql, params, mapped)
            raise mapped from exc

        duration = time.monotonic() - start_time
        if self._metrics:
            self._metrics.record_query(
                duration=duration,
                rows=affected,
                success=True,
                labels={"db": self._database, "operation": "dml"},
            )

        # after_query 钩子链返回 DbResult, 提取 affected_rows 保留 int 契约
        from adapters.database.base import DbResult

        db_result = await self._run_hooks_after(
            sql,
            params,
            DbResult(rows=[], columns=[], affected_rows=affected),
        )
        return db_result.affected_rows

    @override
    async def begin(self) -> None:
        """Begin transaction."""
        pool = await self._ensure_pool()
        conn = await pool.acquire()
        self._tx_conn = conn
        self._in_tx = True

    @override
    async def commit(self) -> None:
        """Commit transaction."""
        if self._in_tx and self._tx_conn is not None:
            await self._tx_conn.execute("COMMIT")
            pool = await self._ensure_pool()
            await pool.release(self._tx_conn)
            self._tx_conn = None
            self._in_tx = False
            if self._metrics:
                self._metrics.record_transaction(committed=True, labels={"db": self._database})

    @override
    async def rollback(self) -> None:
        """Rollback transaction."""
        if self._in_tx and self._tx_conn is not None:
            await self._tx_conn.execute("ROLLBACK")
            pool = await self._ensure_pool()
            await pool.release(self._tx_conn)
            self._tx_conn = None
            self._in_tx = False
            if self._metrics:
                self._metrics.record_transaction(committed=False, labels={"db": self._database})

    @override
    async def in_transaction(self) -> bool:
        """Check if in transaction."""
        return self._in_tx

    @override
    async def ping(self) -> bool:
        """Send heartbeat to check connection."""
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return True
        except Exception:
            return False

    @override
    async def is_healthy(self) -> bool:
        """Check connection pool health."""
        try:
            pool = await self._ensure_pool()
            return pool.get_idle_size() > 0 or pool.get_size() < pool.get_max_size()
        except Exception:
            return False

    @override
    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
            self._in_tx = False
            self._tx_conn = None


__all__ = ["PostgreSqlClient"]


def _column_dtype_hint(python_type: Any) -> str:
    """asyncpg 字段类型 → corecore dtype hint 字符串。

    当前未接到强类型元数据时回退 'auto'，由 corecore 端做按值推断。
    """
    return "auto"
