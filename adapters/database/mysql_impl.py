# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""MySQL 数据库实现(占位).

用法::

    from adapters.database import MySqlClient

    client = MySqlClient(
        host="localhost",  # pragma: allowlist secret
        port=3306,
        user="root",  # pragma: allowlist secret
        password="password",  # pragma: allowlist secret
        database="test",
    )
    result = await client.query("SELECT * FROM users WHERE id = %s", (1,))
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, override

from adapters.database.base import DbClient, DbResult

if TYPE_CHECKING:
    import aiomysql

try:
    import aiomysql
except ImportError:
    aiomysql = None  # type: ignore[assignment]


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
    ) -> None:
        """Initialize MySqlClient.

        Args:
            host: MySQL server host.
            user: MySQL username.
            password: MySQL password.
            database: Database name.
            port: MySQL server port, defaults to 3306.
            pool_size: Connection pool size, defaults to 10.

        Raises:
            RuntimeError: If aiomysql is not installed.
        """
        if aiomysql is None:
            msg = "MySqlClient 需要安装 aiomysql: pip install aiomysql"
            raise RuntimeError(msg)

        self._host = host
        self._port = port
        self._user = user
        self._password = password
        self._database = database
        self._pool_size = pool_size
        self._pool: aiomysql.Pool | None = None

    async def _ensure_pool(self) -> aiomysql.Pool:
        """Ensure connection pool is created.

        Returns:
            aiomysql.Pool: The connection pool.
        """
        if self._pool is None:
            self._pool = await aiomysql.create_pool(
                host=self._host,
                port=self._port,
                user=self._user,
                password=self._password,
                db=self._database,
                minsize=1,
                maxsize=self._pool_size,
                autocommit=True,
            )
        return self._pool

    @override
    async def query(self, sql: str, params: tuple[Any, ...] | None = None) -> DbResult:
        """Execute a SELECT query and return results.

        Returns:
            DbResult: Query result with rows and columns.
        """
        pool = await self._ensure_pool()
        async with pool.acquire() as conn, conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(sql, params)
            rows = await cur.fetchall()
            columns = [desc[0] for desc in cur.description] if cur.description else []
            return DbResult(rows=list(rows), columns=columns)

    @override
    async def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> int:
        """Execute an INSERT/UPDATE/DELETE and return row count.

        Returns:
            int: Number of rows affected.
        """
        pool = await self._ensure_pool()
        async with pool.acquire() as conn, conn.cursor() as cur:
            await cur.execute(sql, params)
            return cur.rowcount

    @override
    async def close(self) -> None:
        """Close the connection pool."""
        if self._pool:
            self._pool.close()
            await self._pool.wait_closed()
            self._pool = None


__all__ = ["MySqlClient"]
