# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PostgreSQL 客户端单元测试.

本文件目前只覆盖 P0-5: DML execute() 路径必须调用 after_query 钩子.
PG 客户端真实连接需要 ``asyncpg``, 测试环境不一定安装, 这里用
``inspect.getsource`` 静态校验源码, 避免依赖完整 DB stack.
"""

from __future__ import annotations

import pytest


# PG impl 模块顶层只 ``TYPE_CHECKING: import asyncpg``, 真实 import 是方法体内
# 懒加载, 因此 inspect.getsource 不需要 asyncpg. 只有 ``PostgreSqlClient.__init__``
# 真实运行时会校验 (这里不构造实例, 因此无依赖).


class _TestP0PostgreSQLHooksAfterExecute:
    """P0-5: PG DML 路径必须调用 after_query 钩子.

    历史 bug: PG 的 execute() 路径漏调 ``_run_hooks_after``, 让
    audit / metrics 等横切关注点对 DML 不可见.

    修复: 在 execute() 末尾追加
        ``await self._run_hooks_after(sql, params, DbResult(...))``
    并把 affected_rows 写入 DbResult, 与 query() 路径语义一致.
    """

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_invokes_after_hook() -> None:
        import inspect

        from adapters.database.postgresql_impl import PostgreSqlClient

        src = inspect.getsource(PostgreSqlClient.execute)
        assert "_run_hooks_after" in src, (
            "PostgreSqlClient.execute 必须调用 _run_hooks_after (P0-5 修复)"
        )
        # 包成 DbResult, 让钩子看到 affected_rows 字段.
        assert "DbResult" in src, (
            "PostgreSqlClient.execute 应包 DbResult 传给 _run_hooks_after"
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_passes_affected_rows_in_db_result() -> None:
        """DbResult 中应包含 ``affected`` 的真实行数, 不是写死 0.

        实现里通常是 ``DbResult(rows=[], columns=[], affected_rows=affected)``.
        防止有人未来错写成 ``affected_rows=0``.
        """
        import inspect
        import re

        from adapters.database.postgresql_impl import PostgreSqlClient

        src = inspect.getsource(PostgreSqlClient.execute)
        # ``affected_rows=<变量名>`` 这种动态传参形式.
        match = re.search(r"affected_rows\s*=\s*(\w+)", src)
        assert match is not None, (
            "DbResult 的 affected_rows 字段必须是变量, 不是字面量 0"
        )
        var = match.group(1)
        assert var != "0", (
            f"affected_rows 不能写死为 0 (P0-5 修复必须用真实变量, 实际={var!r})"
        )


TestP0PostgreSQLHooksAfterExecute = _TestP0PostgreSQLHooksAfterExecute


__all__ = [
    "TestP0PostgreSQLHooksAfterExecute",
]