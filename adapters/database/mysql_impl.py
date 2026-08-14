# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""MySQL 数据库实现.

用法::

    from adapters.database import MySqlClient

    client = MySqlClient(
        host="localhost",
        port=3306,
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
)
from adapters.database.metrics import DbMetricsCollector

if TYPE_CHECKING:
    import aiomysql


# corecore 加速: SQL 结果集 → Polars DataFrame (Python fallback)


class MySqlClient(DbClient):
    """MySQL 异步客户端.

    需要安装: pip install aiomysql
    """

    def __init__(
        self,
        host: str,
        user: str,
        password: str,
        database: str,
        *,
        port: int = 3306,
        pool_size: int = 10,
        min_pool_size: int = 1,
        pool_recycle: int = 3600,
        connect_timeout: float = 10.0,
        read_timeout: float = 30.0,
        write_timeout: float = 30.0,
        hooks: list[Any] | None = None,
        metrics: DbMetricsCollector | None = None,
    ) -> None:
        """Initialize MySqlClient.

        Args:
            host: MySQL server host.
            user: MySQL username.
            password: MySQL password.
            database: Database name.
            port: MySQL server port, defaults to 3306.
            pool_size: Connection pool size, defaults to 10.
            min_pool_size: Minimum pool size, defaults to 1.
            pool_recycle: Connection recycle time in seconds, defaults to 3600.
            connect_timeout: Connection timeout in seconds, defaults to 10.0.
            read_timeout: Read timeout in seconds, defaults to 30.0.
            write_timeout: Write timeout in seconds, defaults to 30.0.
            hooks: 可选的钩子列表.
            metrics: 可选的指标收集器.

        Raises:
            RuntimeError: If aiomysql is not installed.
        """
        try:
            import aiomysql  # ruff: ignore[unused-import]
        except ImportError:
            msg = "MySqlClient 需要安装 aiomysql: pip install aiomysql"
            raise RuntimeError(msg) from None

        super().__init__(hooks=hooks, metrics=metrics)

        self._host = host
        self._port = port
        self._user = user
        self._password = password
        self._database = database
        self._pool_size = pool_size
        self._min_pool_size = min_pool_size
        self._pool_recycle = pool_recycle
        self._connect_timeout = connect_timeout
        self._read_timeout = read_timeout
        self._write_timeout = write_timeout
        self._pool: aiomysql.Pool | None = None
        self._in_tx: bool = False
        self._tx_conn: aiomysql.Connection | None = None

    async def _ensure_pool(self) -> aiomysql.Pool:
        """Ensure connection pool is created."""
        import aiomysql

        if self._pool is None:
            self._pool = await aiomysql.create_pool(
                host=self._host,
                port=self._port,
                user=self._user,
                password=self._password,
                db=self._database,
                minsize=self._min_pool_size,
                maxsize=self._pool_size,
                pool_recycle=self._pool_recycle,
                connect_timeout=self._connect_timeout,
                read_timeout=self._read_timeout,
                write_timeout=self._write_timeout,
                autocommit=True,
            )
            if self._metrics:
                self._metrics.set_pool_size(self._pool.size())  # type: ignore[attr-defined]
        return self._pool

    def _map_error(self, exc: Exception, sql: str, params: Any) -> Exception:
        """Map aiomysql errors to DbError types."""
        import aiomysql

        if isinstance(exc, aiomysql.OperationalError):
            error_code = getattr(exc, "args", [None])[0] if hasattr(exc, "args") and exc.args else None

            if error_code == 1045:
                return DbConnectionError(f"认证失败: {exc}", sql=sql, params=params)
            if error_code == 2003 or error_code == 2006 or error_code == 2013:
                return DbConnectionError(f"连接失败: {exc}", sql=sql, params=params)
            if error_code == 1062:
                return ConstraintViolationError(
                    f"主键/唯一索引冲突: {exc}",
                    constraint_name=None,
                    sql=sql,
                    params=params,
                )
            if error_code == 1451 or error_code == 1452:
                return ConstraintViolationError(f"外键约束失败: {exc}", sql=sql, params=params)
            if error_code == 1213:
                from adapters.database.errors import DeadlockError
                return DeadlockError(str(exc), sql=sql, params=params)
            if error_code == 1205:
                from adapters.database.errors import QueryTimeoutError
                return QueryTimeoutError(f"锁等待超时: {exc}", timeout=self._read_timeout, sql=sql, params=params)
            if error_code == 1146:
                return QuerySyntaxError(f"表不存在: {exc}", sql=sql, params=params)
            if error_code == 1054:
                return QuerySyntaxError(f"列不存在: {exc}", sql=sql, params=params)
            if error_code == 1064:
                return QuerySyntaxError(f"SQL 语法错误: {exc}", sql=sql, params=params)
            if error_code == 1040:
                from adapters.database.errors import RateLimitError
                return RateLimitError(f"连接数超限: {exc}", sql=sql, params=params)

        if isinstance(exc, asyncio.TimeoutError):
            return QueryTimeoutError(str(exc), timeout=self._read_timeout, sql=sql, params=params)

        if isinstance(exc, aiomysql.Warning):
            return exc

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
        import aiomysql

        sql, params = await self._run_hooks_before(sql, params)

        start_time = time.monotonic()
        acquire_start = time.monotonic()
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as conn, conn.cursor(aiomysql.DictCursor) as cur:
                if self._metrics:
                    self._metrics.record_connection_acquired(duration=time.monotonic() - acquire_start)

                timeout_val = timeout or self._read_timeout
                await asyncio.wait_for(cur.execute(sql, params), timeout=timeout_val)
                rows = await cur.fetchall()
                columns = [desc[0] for desc in cur.description] if cur.description else []

                # polars 直接从行元组创建，避免 list() 复制开销
                import polars as _pl

                if rows:
                    df = _pl.DataFrame(rows, schema=columns, orient="row")
                else:
                    df = _pl.DataFrame(schema=columns)
                result = DbResult.from_polars(df, columns)

        except Exception as exc:
            mapped = self._map_error(exc, sql, params)
            await self._run_hooks_error(sql, params, mapped)
            if self._metrics:
                self._metrics.record_query(
                    duration=time.monotonic() - start_time,
                    success=False,
                    labels={"db": self._database, "operation": "select"},
                )
            raise mapped from exc

        duration = time.monotonic() - start_time
        if self._metrics:
            self._metrics.record_query(
                duration=duration,
                rows=len(result.rows),
                success=True,
                labels={"db": self._database, "operation": "select"},
            )
            self._metrics.record_connection_released()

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
        acquire_start = time.monotonic()
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as conn, conn.cursor() as cur:
                if self._metrics:
                    self._metrics.record_connection_acquired(duration=time.monotonic() - acquire_start)

                timeout_val = timeout or self._write_timeout
                await asyncio.wait_for(cur.execute(sql, params), timeout=timeout_val)
                affected = cur.rowcount

        except Exception as exc:
            mapped = self._map_error(exc, sql, params)
            await self._run_hooks_error(sql, params, mapped)
            if self._metrics:
                self._metrics.record_query(
                    duration=time.monotonic() - start_time,
                    success=False,
                    labels={"db": self._database, "operation": "dml"},
                )
            raise mapped from exc

        duration = time.monotonic() - start_time
        if self._metrics:
            self._metrics.record_query(
                duration=duration,
                rows=affected,
                success=True,
                labels={"db": self._database, "operation": "dml"},
            )
            self._metrics.record_connection_released()

        # after_query 钩子链返回 DbResult, 提取 affected_rows 保留 int 契约
        from adapters.database.base import DbResult

        db_result = await self._run_hooks_after(
            sql,
            params,
            DbResult(rows=[], columns=[], affected_rows=affected),
        )
        return db_result.affected_rows

    @override
    async def executemany(
        self,
        sql: str,
        params_list: list[tuple[Any, ...]],
        *,
        timeout: float | None = None,
    ) -> int:
        """Execute batch DML statements.

        方案 (b): after_query 钩子链返回 DbResult, 从 affected_rows 提取 int 返.
        """
        sql, _ = await self._run_hooks_before(sql, None)

        start_time = time.monotonic()
        total = 0
        try:
            pool = await self._ensure_pool()
            async with pool.acquire() as conn, conn.cursor() as cur:
                timeout_val = timeout or self._write_timeout * len(params_list)
                await asyncio.wait_for(cur.executemany(sql, params_list), timeout=timeout_val)
                total = cur.rowcount

        except Exception as exc:
            mapped = self._map_error(exc, sql, params_list)
            await self._run_hooks_error(sql, params_list, mapped)
            if self._metrics:
                self._metrics.record_query(
                    duration=time.monotonic() - start_time,
                    success=False,
                    labels={"db": self._database, "operation": "executemany"},
                )
            raise mapped from exc

        duration = time.monotonic() - start_time
        if self._metrics:
            self._metrics.record_query(
                duration=duration,
                rows=total,
                success=True,
                labels={"db": self._database, "operation": "executemany"},
            )
            self._metrics.record_connection_released()

        # after_query 钩子链返回 DbResult, 提取 affected_rows 保留 int 契约
        from adapters.database.base import DbResult

        db_result = await self._run_hooks_after(
            sql,
            None,
            DbResult(rows=[], columns=[], affected_rows=total),
        )
        return db_result.affected_rows

    @override
    async def begin(self) -> None:
        """Begin transaction."""
        pool = await self._ensure_pool()
        self._tx_conn = await pool.acquire()
        self._in_tx = True
        await self._tx_conn.autocommit(False)

    @override
    async def commit(self) -> None:
        """Commit transaction."""
        if self._in_tx and self._tx_conn is not None:
            await self._tx_conn.commit()
            self._tx_conn.close()
            self._tx_conn = None
            self._in_tx = False
            if self._metrics:
                self._metrics.record_transaction(committed=True, labels={"db": self._database})

    @override
    async def rollback(self) -> None:
        """Rollback transaction."""
        if self._in_tx and self._tx_conn is not None:
            await self._tx_conn.rollback()
            self._tx_conn.close()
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
            async with pool.acquire() as conn, conn.cursor() as cur:
                await cur.execute("SELECT 1")
            return True
        except Exception:
            return False

    @override
    async def is_healthy(self) -> bool:
        """Check connection pool health."""
        try:
            pool = await self._ensure_pool()
            return pool.size() < pool.maxsize or pool.freesize > 0
        except Exception:
            return False

    @override
    async def close(self) -> None:
        """Close the connection pool."""
        if self._tx_conn is not None:
            self._tx_conn.close()
            self._tx_conn = None
        if self._pool is not None:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None
            self._in_tx = False


__all__ = ["MySqlClient"]


def _column_dtype_hint(python_type: Any) -> str:
    """根据 Python 字段类型推断 dtype hint。

    aiomysql 没有稳定的列类型元数据，目前统一返回 'auto'，
    由 corecore 自动按 int/float/bool/str 顺序推断。
    """
    return "auto"
