# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""MySQL 客户端单元测试.

测试 MySqlClient 的事务管理功能，确保 begin/commit/rollback 正确管理连接。
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

pytest.importorskip("aiomysql", reason="aiomysql not installed")


class _TestMySqlTransactionManagement:
    """MySQL 事务管理测试。

    验证 begin/commit/rollback 正确管理连接：
    - begin() 获取连接并保存到 self._tx_conn
    - commit() 提交事务并归还连接
    - rollback() 回滚事务并归还连接
    - close() 清理事务连接后再关闭连接池
    """

    @pytest.fixture
    def mock_pool(self) -> MagicMock:
        """创建模拟连接池。"""
        pool = MagicMock()
        mock_conn = MagicMock()
        mock_conn.autocommit = AsyncMock()
        mock_conn.commit = AsyncMock()
        mock_conn.rollback = AsyncMock()
        mock_conn.close = MagicMock()
        pool.acquire = AsyncMock(return_value=mock_conn)
        pool.close = MagicMock()
        pool.wait_closed = AsyncMock()
        return pool

    @pytest.fixture
    def client(self, mock_pool: MagicMock) -> "MySqlClient":
        """创建带 mock 池的客户端。"""
        from adapters.database.mysql_impl import MySqlClient

        client = MySqlClient.__new__(MySqlClient)
        client._host = "localhost"
        client._port = 3306
        client._user = "test_user"
        client._password = "test_password"
        client._database = "test_db"
        client._pool_size = 10
        client._min_pool_size = 1
        client._pool_recycle = 3600
        client._connect_timeout = 10.0
        client._read_timeout = 30.0
        client._write_timeout = 30.0
        client._pool = mock_pool
        client._in_tx = False
        client._tx_conn = None
        client._hooks = []
        client._metrics = None
        return client

    @pytest.mark.asyncio
    async def test_begin_acquires_and_saves_connection(self, client: "MySqlClient", mock_pool: MagicMock) -> None:
        """验证 begin() 获取连接并保存。"""
        mock_conn = await mock_pool.acquire()

        await client.begin()

        assert client._tx_conn is mock_conn
        assert client._in_tx is True
        mock_conn.autocommit.assert_called_once_with(False)

    @pytest.mark.asyncio
    async def test_commit_submits_and_releases_connection(self, client: "MySqlClient", mock_pool: MagicMock) -> None:
        """验证 commit() 提交并归还连接。"""
        mock_conn = await mock_pool.acquire()
        client._tx_conn = mock_conn
        client._in_tx = True

        await client.commit()

        mock_conn.commit.assert_called_once()
        mock_conn.close.assert_called_once()
        assert client._tx_conn is None
        assert client._in_tx is False

    @pytest.mark.asyncio
    async def test_rollback_reverts_and_releases_connection(self, client: "MySqlClient", mock_pool: MagicMock) -> None:
        """验证 rollback() 回滚并归还连接。"""
        mock_conn = await mock_pool.acquire()
        client._tx_conn = mock_conn
        client._in_tx = True

        await client.rollback()

        mock_conn.rollback.assert_called_once()
        mock_conn.close.assert_called_once()
        assert client._tx_conn is None
        assert client._in_tx is False

    @pytest.mark.asyncio
    async def test_commit_without_transaction_does_nothing(self, client: "MySqlClient") -> None:
        """验证非事务状态下 commit() 不做任何事。"""
        client._tx_conn = None
        client._in_tx = False

        await client.commit()

        assert client._in_tx is False

    @pytest.mark.asyncio
    async def test_rollback_without_transaction_does_nothing(self, client: "MySqlClient") -> None:
        """验证非事务状态下 rollback() 不做任何事。"""
        client._tx_conn = None
        client._in_tx = False

        await client.rollback()

        assert client._in_tx is False

    @pytest.mark.asyncio
    async def test_in_transaction_reflects_state(self, client: "MySqlClient", mock_pool: MagicMock) -> None:
        """验证 in_transaction() 正确反映状态。"""
        assert await client.in_transaction() is False

        mock_conn = await mock_pool.acquire()
        client._tx_conn = mock_conn
        client._in_tx = True

        assert await client.in_transaction() is True

    @pytest.mark.asyncio
    async def test_close_closes_transaction_connection_first(self, client: "MySqlClient", mock_pool: MagicMock) -> None:
        """验证 close() 先关闭事务连接，再关闭连接池。"""
        mock_conn = await mock_pool.acquire()
        client._tx_conn = mock_conn
        client._in_tx = True
        client._pool = mock_pool

        await client.close()

        mock_conn.close.assert_called_once()
        mock_pool.close.assert_called_once()
        mock_pool.wait_closed.assert_called_once()
        assert client._tx_conn is None
        assert client._pool is None

    @pytest.mark.asyncio
    async def test_close_without_transaction_connection(self, client: "MySqlClient", mock_pool: MagicMock) -> None:
        """验证无事务连接时 close() 直接关闭池。"""
        client._tx_conn = None
        client._pool = mock_pool

        await client.close()

        mock_pool.close.assert_called_once()
        mock_pool.wait_closed.assert_called_once()


# ---------------------------------------------------------------------------
# P0-5: DML execute() / executemany() 路径必须调用 _run_hooks_after
# ---------------------------------------------------------------------------
#
# 历史 bug: PG/MySQL 的 execute()/executemany() 路径漏调 after_query 钩子,
# 让 audit / metrics 等依赖 ``after_query`` 的横切关注点对 DML 不可见.
#
# 修复:
# - 在 execute() 末尾追加 ``await self._run_hooks_after(sql, params, DbResult(...))``
# - MySQL executemany() 同样处理.
#
# 本测试通过 inspect.getsource 静态校验源码, 不依赖真实数据库连接, 避免
# 测试环境需要 aiomysql + 真实 MySQL 实例.


class _TestP0MySqlHooksAfterExecute:
    """P0-5: MySQL DML 路径必须调用 after_query 钩子."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_invokes_after_hook() -> None:
        import inspect

        from adapters.database.mysql_impl import MySqlClient

        src = inspect.getsource(MySqlClient.execute)
        assert "_run_hooks_after" in src, (
            "MySqlClient.execute 必须调用 _run_hooks_after (P0-5 修复)"
        )
        # 包成 DbResult 让钩子看到 affected_rows, 与 query() 路径语义一致.
        assert "DbResult" in src, (
            "MySqlClient.execute 应包 DbResult 传给 _run_hooks_after"
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_executemany_invokes_after_hook() -> None:
        import inspect

        from adapters.database.mysql_impl import MySqlClient

        src = inspect.getsource(MySqlClient.executemany)
        assert "_run_hooks_after" in src, (
            "MySqlClient.executemany 必须调用 _run_hooks_after (P0-5 修复)"
        )


# 类别名（pytest 自动发现）
TestMySqlTransactionManagement = _TestMySqlTransactionManagement
TestP0MySqlHooksAfterExecute = _TestP0MySqlHooksAfterExecute

__all__ = [
    "TestMySqlTransactionManagement",
    "TestP0MySqlHooksAfterExecute",
]
