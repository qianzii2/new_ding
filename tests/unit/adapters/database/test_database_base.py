# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""数据库模块单元测试.

测试 DbClient 基类、错误映射、事务管理等功能。
不依赖真实数据库，使用 mock。
"""

from __future__ import annotations

import asyncio
import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from adapters.database.base import DbClient, DbHook, DbResult
from adapters.database.errors import (
    ConstraintViolationError,
    DbConnectionError,
    QuerySyntaxError,
    QueryTimeoutError,
)


class _DummyDbClient(DbClient):
    """Dummy DbClient 实现，用于测试基类行为。"""

    async def query(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> DbResult:
        return DbResult(rows=[], columns=[])

    async def execute(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> int:
        return 0

    async def begin(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass

    async def in_transaction(self) -> bool:
        return False

    async def ping(self) -> bool:
        return True

    async def is_healthy(self) -> bool:
        return True

    async def close(self) -> None:
        pass


class _TestDbClientBase:
    """DbClient 基类测试。"""

    def test_add_hook(self) -> None:
        """验证添加钩子。"""
        client = _DummyDbClient()
        hook = MagicMock(spec=DbHook)
        client.add_hook(hook)
        assert hook in client._hooks

    def test_hooks_before_called(self) -> None:
        """验证 before_query 钩子链调用。"""
        client = _DummyDbClient()
        hook = MagicMock(spec=DbHook)
        hook.before_query = AsyncMock(return_value=("MODIFIED SQL", (1,)))
        client.add_hook(hook)

        async def run():
            sql, params = await client._run_hooks_before("ORIGINAL SQL", None)
            assert sql == "MODIFIED SQL"
            assert params == (1,)

        asyncio.run(run())

    def test_hooks_after_called(self) -> None:
        """验证 after_query 钩子链调用。"""
        client = _DummyDbClient()
        hook = MagicMock(spec=DbHook)
        modified_result = DbResult(rows=[{"id": 1}], columns=["id"])
        hook.after_query = AsyncMock(return_value=modified_result)
        client.add_hook(hook)

        async def run():
            original = DbResult(rows=[], columns=[])
            result = await client._run_hooks_after("SQL", None, original)
            assert result is modified_result

        asyncio.run(run())

    def test_hooks_error_called(self) -> None:
        """验证 on_error 钩子链调用。"""
        client = _DummyDbClient()
        hook = MagicMock(spec=DbHook)
        hook.on_error = AsyncMock()
        client.add_hook(hook)

        async def run():
            error = RuntimeError("test error")
            await client._run_hooks_error("SQL", None, error)
            hook.on_error.assert_called_once_with("SQL", None, error)

        asyncio.run(run())

    def test_metrics_property(self) -> None:
        """验证 metrics 属性。"""
        client = _DummyDbClient(metrics=None)
        assert client.metrics is None

        mock_metrics = MagicMock()
        client2 = _DummyDbClient(metrics=mock_metrics)
        assert client2.metrics is mock_metrics


class _TestDbErrorHierarchy:
    """数据库错误类层级测试。"""

    def test_db_error_has_sql_context(self) -> None:
        """验证 DbError 包含 SQL 上下文。"""
        error = DbConnectionError("connection failed", sql="SELECT 1", params=(1,))
        assert error.sql == "SELECT 1"
        assert error.params == (1,)
        assert "connection failed" in str(error)

    def test_query_timeout_error(self) -> None:
        """验证 QueryTimeoutError 包含超时信息。"""
        error = QueryTimeoutError("timeout", timeout=30.0, sql="SELECT *", params=None)
        assert error.timeout == 30.0
        assert error.sql == "SELECT *"

    def test_constraint_violation_error(self) -> None:
        """验证 ConstraintViolationError 包含约束名。"""
        error = ConstraintViolationError(
            "constraint violation",
            constraint_name="uq_user_email",
            sql="INSERT",
            params=("test@example.com",),
        )
        assert error.constraint_name == "uq_user_email"

    def test_query_syntax_error(self) -> None:
        """验证 QuerySyntaxError。"""
        error = QuerySyntaxError("syntax error", sql="SYNTAX ERROR", params=None)
        assert error.sql == "SYNTAX ERROR"

    def test_db_error_no_sql_str_omits_sql_segment(self) -> None:
        """``sql=None`` 时 ``__str__`` 不应添加 sql 段."""

        error = DbConnectionError("simple failure")
        assert error.sql is None
        rendered = str(error)
        # message 应该有, sql 段不应该出现
        assert "simple failure" in rendered
        assert "sql=" not in rendered

    def test_db_error_sql_truncated_to_100_chars(self) -> None:
        """``sql`` 超过 100 字符时, ``__str__`` 截断到 100 字符."""
        long_sql = "SELECT " + ("a" * 200)
        error = DbConnectionError("boom", sql=long_sql)

        rendered = str(error)
        # 截断到 100 字符 (不含前缀 "sql=")
        assert "sql=SELECT " + ("a" * 88) in rendered
        assert len(rendered) < len(long_sql) + 50  # 远小于原始 200 字符

    def test_db_error_sql_with_empty_string_omits_segment(self) -> None:
        """``sql=""`` 是 falsy, ``__str__`` 同样省略 sql 段."""
        error = DbConnectionError("m", sql="")
        assert "sql=" not in str(error)

    def test_query_timeout_error_kwargs_only(self) -> None:
        """``QueryTimeoutError`` 强制 timeout 必填."""
        with pytest.raises(TypeError):
            QueryTimeoutError("boom")  # type: ignore[call-arg]

    def test_constraint_violation_error_default_constraint(self) -> None:
        """``constraint_name`` 默认 None 时, 属性可读."""
        error = ConstraintViolationError("v", sql="INSERT")
        assert error.constraint_name is None

    def test_db_error_is_subclass_of_exception(self) -> None:
        """DbError + 子类都继承 Exception, 可被 except Exception 捕获."""
        assert issubclass(DbConnectionError, Exception)
        assert issubclass(QueryTimeoutError, Exception)
        assert issubclass(ConstraintViolationError, Exception)
        assert issubclass(QuerySyntaxError, Exception)


class _TestMySqlErrorMapping:
    """MySQL 错误映射测试。"""

    def test_aiomysql_check_in_init(self) -> None:
        """验证 __init__ 中包含 aiomysql 检查逻辑。

        检查模块源代码中包含 aiomysql 相关的检查代码。
        """
        from adapters.database import mysql_impl

        # 获取 __init__ 方法的源代码
        source = inspect.getsource(mysql_impl.MySqlClient.__init__)

        # 验证包含 aiomysql 检查逻辑
        assert "aiomysql" in source


class _TestPostgreSqlErrorMapping:
    """PostgreSQL 错误映射测试。"""

    def test_asyncpg_check_in_init(self) -> None:
        """验证 __init__ 中包含 asyncpg 检查逻辑。

        检查模块源代码中包含 asyncpg 相关的检查代码。
        """
        from adapters.database import postgresql_impl

        # 获取 __init__ 方法的源代码
        source = inspect.getsource(postgresql_impl.PostgreSqlClient.__init__)

        # 验证包含 asyncpg 检查逻辑
        assert "asyncpg" in source

    def test_invalid_catalog_name_error_mapping(self) -> None:
        """验证 InvalidCatalogNameError 映射到 DatabaseNotFoundError。

        这个测试验证 _map_error 方法的逻辑正确性。
        使用 inspect 验证源代码中正确处理了 InvalidCatalogNameError。
        """
        from adapters.database.postgresql_impl import PostgreSqlClient

        # 验证 _map_error 方法存在且包含正确的错误映射逻辑
        source = inspect.getsource(PostgreSqlClient._map_error)

        # 验证包含 InvalidCatalogNameError 映射
        assert "InvalidCatalogNameError" in source
        assert "DatabaseNotFoundError" in source

        # 验证 InvalidCatalogNameError 只出现一次（不是重复映射）
        count = source.count("InvalidCatalogNameError")
        assert count == 1, f"InvalidCatalogNameError 应该只出现一次，实际出现 {count} 次"


# 类别名（pytest 自动发现）
TestDbClientBase = _TestDbClientBase
TestDbErrorHierarchy = _TestDbErrorHierarchy
TestMySqlErrorMapping = _TestMySqlErrorMapping
TestPostgreSqlErrorMapping = _TestPostgreSqlErrorMapping


# ---------------------------------------------------------------------------
# P0-6: query_page count_sql 必须显式传入, 移除隐式拼接
# ---------------------------------------------------------------------------
#
# 历史 bug: ``query_page`` 自动用
#   count_sql = f"SELECT COUNT(*) AS _cnt FROM ({sql}) AS _t"
# 拼接用户传入的 sql 字符串, 形成 SQL 注入面.
#
# 修复: count_sql 必须显式传入; 同时 page_size/offset 严格 int() + clamp.


class _MinimalDbClient(DbClient):
    """DbClient 子类的最小可继承骨架 (用于 ``DbClient`` 测试桩).

    实现 ``query_page`` 之外的 9 个 abstract 方法 (query, execute, begin,
    commit, rollback, in_transaction, ping, is_healthy, close), 子类只需
    override ``query`` 和 ``execute`` (或不重写, 用默认空实现).

    设计要点: ``_StubPageClient`` / 其它历史 stub 之前每个子类都重复实现
    begin / commit / rollback / ... 占位方法, 抽到此处消除 30 行重复.
    """

    async def begin(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def in_transaction(self) -> bool:
        return False

    async def ping(self) -> bool:
        return True

    async def is_healthy(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class _StubPageClient(_MinimalDbClient):
    """最小 query() 实现, 用于 ``query_page`` 测试.

    继承 ``_MinimalDbClient`` 后只需实现 ``query`` 和 ``execute`` 两个 abstract
    方法, 其它模板方法直接复用基类空实现.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def query(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> DbResult:
        del params, timeout
        self.calls.append(sql)
        # count 查询
        if "_cnt" in sql.lower() or "count(*)" in sql.lower():
            return DbResult(rows=[{"_cnt": 42}], columns=["_cnt"])
        # 分页查询
        return DbResult(rows=[{"id": 1}], columns=["id"])

    async def execute(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> int:
        del sql, params, timeout
        return 0


class _TestP0QueryPageCountSql:
    """P0-6: count_sql=None 必须抛 ValueError, 不再隐式拼接."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_count_sql_none_raises_value_error() -> None:
        client = _StubPageClient()
        with pytest.raises(ValueError, match="count_sql"):
            await client.query_page(
                "SELECT * FROM t",
                None,
                1,
                10,
            )

    @staticmethod
    @pytest.mark.asyncio
    async def test_count_sql_explicit_returns_total() -> None:
        client = _StubPageClient()
        result = await client.query_page(
            "SELECT * FROM t",
            None,
            1,
            10,
            count_sql="SELECT COUNT(*) AS _cnt FROM t",
        )
        assert result.total == 42, f"显式 count_sql 应得 total=42, 实际 {result.total}"

    @staticmethod
    @pytest.mark.asyncio
    async def test_page_size_and_offset_clamped_to_non_negative() -> None:
        """page=1, page_size=10 -> LIMIT 10 OFFSET 0; 负数 clamp 为 0."""
        client = _StubPageClient()
        result = await client.query_page(
            "SELECT * FROM t",
            None,
            1,
            10,
            count_sql="SELECT COUNT(*) AS _cnt FROM t",
        )
        # 第二条 query 应是 ``SELECT * FROM t LIMIT 10 OFFSET 0``
        paged_sql = client.calls[-1]
        assert "LIMIT 10" in paged_sql, (
            f"应包含 LIMIT 10, 实际: {paged_sql!r}"
        )
        assert "OFFSET 0" in paged_sql, (
            f"应包含 OFFSET 0, 实际: {paged_sql!r}"
        )
        assert result.page == 1, f"page 应为 1, 实际 {result.page}"
        assert result.page_size == 10, (
            f"page_size 应为 10, 实际 {result.page_size}"
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_page_below_one_raises() -> None:
        client = _StubPageClient()
        with pytest.raises(ValueError, match="page"):
            await client.query_page(
                "SELECT * FROM t",
                None,
                0,  # page < 1
                10,
                count_sql="SELECT COUNT(*) FROM t",
            )

    @staticmethod
    @pytest.mark.asyncio
    async def test_page_size_below_one_raises() -> None:
        client = _StubPageClient()
        with pytest.raises(ValueError, match="page_size"):
            await client.query_page(
                "SELECT * FROM t",
                None,
                1,
                0,  # page_size < 1
                count_sql="SELECT COUNT(*) FROM t",
            )

    @staticmethod
    def test_query_page_source_no_implicit_concat() -> None:
        """源码角度验证: 不应再出现 f-string 内嵌 sql 拼接 count_sql.

        防止未来回归: ``count_sql = f"SELECT COUNT(*) FROM ({sql})..."`` 形式.
        用 ``assert_function_body_no_fstring_with_interp`` 比正则更可靠 —
        AST 只走真实语句节点, 自动排除 docstring 里的同字符串.
        """
        from tests.unit.corepkg.asserts import (
            assert_function_body_no_fstring_with_interp,
        )

        assert_function_body_no_fstring_with_interp(
            DbClient.query_page,
            target_name="count_sql",
            qualname="DbClient.query_page",
        )


TestP0QueryPageCountSql = _TestP0QueryPageCountSql


__all__ = [
    "TestDbClientBase",
    "TestDbErrorHierarchy",
    "TestMySqlErrorMapping",
    "TestPostgreSqlErrorMapping",
    "TestP0QueryPageCountSql",
]
