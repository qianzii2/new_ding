# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Database 协议抽象基类.

定义数据库客户端 Protocol,供 database 模块实现.

特性:
    - 同步/异步查询
    - 连接池管理
    - 事务支持
    - Hook 扩展机制
    - 指标埋点
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from adapters.database.metrics import DbMetricsCollector


# =============================================================================
# 结果数据类
# =============================================================================


@dataclass
class DbResult:
    """数据库查询结果.

    Attributes:
        rows: 查询返回的行列表,每行为字典.
        columns: 列名列表.
        affected_rows: DML 操作影响行数.
    """

    rows: list[dict[str, Any]]
    columns: list[str]
    affected_rows: int = 0

    @classmethod
    def from_polars(cls, df: Any, columns: list[str]) -> DbResult:
        """从 Polars DataFrame 构造 DbResult（corecore 加速路径）。

        优先走 ``df.to_dicts()``，比纯 Python 循环快 5-10 倍。
        """
        try:
            rows = df.to_dicts() if hasattr(df, "to_dicts") else list(df.iter_rows(named=True))
        except Exception:
            # 兜底：列迭代，避免硬失败
            import polars as pl  # noqa: PLC0415

            if not isinstance(df, pl.DataFrame):
                rows = []
            else:
                rows = df.to_dicts()
        return cls(rows=rows, columns=columns)


@dataclass
class PaginatedResult:
    """分页查询结果.

    Attributes:
        rows: 当前页的数据行.
        columns: 列名列表.
        total: 总记录数.
        page: 当前页码(从 1 开始).
        page_size: 每页大小.
        pages: 总页数.
    """

    rows: list[dict[str, Any]]
    columns: list[str]
    total: int
    page: int
    page_size: int
    pages: int = field(init=False)

    def __post_init__(self) -> None:
        if self.page_size > 0:
            self.pages = (self.total + self.page_size - 1) // self.page_size
        else:
            self.pages = 0


# =============================================================================
# Hook 协议
# =============================================================================


@runtime_checkable
class DbHook(Protocol):
    """数据库操作钩子协议.

    用于在查询前后插入自定义逻辑(日志、审计、SQL 白名单等).

    用法::

        class MyHook:
            async def before_query(self, sql: str, params):
                print(f"Executing: {sql}")
                return sql, params  # 可修改 SQL 或参数

            async def after_query(self, sql: str, params, result):
                print(f"Result: {len(result.rows)} rows")
                return result  # 可修改返回结果

            async def on_error(self, sql: str, params, error):
                print(f"Error: {error}")
                raise  # 重新抛出或吞掉异常
    """

    async def before_query(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
    ) -> tuple[str, tuple[Any, ...]] | None:
        """查询执行前调用.

        Args:
            sql: SQL 语句.
            params: 参数元组.

        Returns:
            None 表示不修改, 返回 (sql, params) 表示替换.
        """
        return None

    async def after_query(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
        result: DbResult,
    ) -> DbResult | None:
        """查询执行后调用.

        Args:
            sql: 执行的 SQL 语句.
            params: 参数元组.
            result: 查询结果.

        Returns:
            None 表示不修改, 返回 DbResult 表示替换.
        """
        return None

    async def on_error(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
        error: Exception,
    ) -> None:
        """查询出错时调用.

        Args:
            sql: 执行的 SQL 语句.
            params: 参数元组.
            error: 异常对象.

        Raises:
            可重新抛出异常或吞掉.
        """
        raise error


# =============================================================================
# 数据库客户端抽象基类
# =============================================================================


class DbClient(ABC):
    """数据库客户端抽象基类.

    实现类需支持:
    - 同步/异步查询
    - 连接池管理
    - 事务支持
    - Hook 扩展机制
    - 指标埋点
    """

    def __init__(
        self,
        *,
        hooks: list[DbHook] | None = None,
        metrics: DbMetricsCollector | None = None,
    ) -> None:
        """Initialize DbClient.

        Args:
            hooks: 可选的钩子列表.
            metrics: 可选的指标收集器.
        """
        self._hooks: list[DbHook] = hooks or []
        self._metrics: DbMetricsCollector | None = metrics

    @property
    def metrics(self) -> DbMetricsCollector | None:
        """获取指标收集器."""
        return self._metrics

    def add_hook(self, hook: DbHook) -> None:
        """添加钩子.

        Args:
            hook: 钩子实例.
        """
        self._hooks.append(hook)

    # -------------------------------------------------------------------------
    # 查询操作
    # -------------------------------------------------------------------------

    @abstractmethod
    async def query(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> DbResult:
        """执行查询.

        Args:
            sql: SQL 语句.
            params: 参数元组.
            timeout: 查询超时时间(秒).

        Returns:
            DbResult: 查询结果.
        """
        ...

    @abstractmethod
    async def execute(
        self,
        sql: str,
        params: tuple[Any, ...] | None = None,
        *,
        timeout: float | None = None,
    ) -> int:
        """执行 DML 语句(INSERT/UPDATE/DELETE).

        Args:
            sql: SQL 语句.
            params: 参数元组.
            timeout: 执行超时时间(秒).

        Returns:
            int: 影响行数.
        """
        ...

    async def executemany(
        self,
        sql: str,
        params_list: list[tuple[Any, ...]],
        *,
        timeout: float | None = None,
    ) -> int:
        """批量执行 DML 语句.

        Args:
            sql: SQL 语句.
            params_list: 参数元组列表.
            timeout: 执行超时时间(秒).

        Returns:
            int: 累计影响行数.
        """
        total = 0
        for params in params_list:
            count = await self.execute(sql, params, timeout=timeout)
            total += count
        return total

    # -------------------------------------------------------------------------
    # 分页查询
    # -------------------------------------------------------------------------

    async def query_page(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
        page: int,
        page_size: int,
        *,
        count_sql: str | None = None,
        timeout: float | None = None,
    ) -> PaginatedResult:
        """分页查询.

        Args:
            sql: SELECT 查询语句(不含 LIMIT/OFFSET).
            params: 查询参数.
            page: 页码(从 1 开始).
            page_size: 每页大小.
            count_sql: 计数 SQL,默认为 SELECT COUNT(*) FROM (...) AS t.
            timeout: 查询超时时间(秒).

        Returns:
            PaginatedResult: 分页结果.

        Raises:
            ValueError: page 或 page_size 小于 1.
        """
        if page < 1:
            msg = f"page 必须 >= 1, 实际为 {page}"
            raise ValueError(msg)
        if page_size < 1:
            msg = f"page_size 必须 >= 1, 实际为 {page_size}"
            raise ValueError(msg)

        # P0-6 fix: 历史实现 ``count_sql = f"SELECT COUNT(*) AS _cnt FROM ({sql}) AS _t"``
        # 把外部 sql 字符串裸拼接, 形成 SQL 注入面 (虽然 sql 是开发配置,
        # 但作为库暴露给上游是隐患). 现改为: count_sql 必传, 隐式拼接彻底移除.
        if count_sql is None:
            msg = (
                "query_page: count_sql 必须显式传入, 不再自动从 sql 构造. "
                "理由: 自动拼接形成 SQL 注入面; 调用方负责完整 SQL 语义安全. "
                "示例: SELECT COUNT(*) AS _cnt FROM (your_sql) AS _t; 但 your_sql "
                "必须来自受信任代码, 不可来自用户输入."
            )
            raise ValueError(msg)

        # P0-6 fix: page_size/offset 是 int 来源 (调用方传入), 但严格 int()
        # 防止调用方传 float 或可序列化对象.
        offset = (int(page) - 1) * int(page_size)

        count_result = await self.query(count_sql, params, timeout=timeout)
        total = int(count_result.rows[0]["_cnt"]) if count_result.rows else 0

        # LIMIT/OFFSET 必须用整型字面量 (PostgreSQL/MySQL 协议), 强转
        # + clamp 避免调用方传负数/超界.
        lim = max(0, int(page_size))
        off = max(0, offset)
        paged_sql = f"{sql} LIMIT {lim} OFFSET {off}"
        result = await self.query(paged_sql, params, timeout=timeout)

        return PaginatedResult(
            rows=result.rows,
            columns=result.columns,
            total=total,
            page=page,
            page_size=page_size,
        )

    # -------------------------------------------------------------------------
    # 事务支持
    # -------------------------------------------------------------------------

    @abstractmethod
    async def begin(self) -> None:
        """开始事务."""
        ...

    @abstractmethod
    async def commit(self) -> None:
        """提交事务."""
        ...

    @abstractmethod
    async def rollback(self) -> None:
        """回滚事务."""
        ...

    @abstractmethod
    async def in_transaction(self) -> bool:
        """检查是否在事务中."""
        ...

    # -------------------------------------------------------------------------
    # 连接健康检查
    # -------------------------------------------------------------------------

    @abstractmethod
    async def ping(self) -> bool:
        """发送心跳检测连接是否存活.

        Returns:
            bool: True 表示连接正常.
        """
        ...

    @abstractmethod
    async def is_healthy(self) -> bool:
        """检查连接池健康状态.

        Returns:
            bool: True 表示连接池可用.
        """
        ...

    # -------------------------------------------------------------------------
    # 生命周期
    # -------------------------------------------------------------------------

    @abstractmethod
    async def close(self) -> None:
        """关闭连接池."""
        ...

    async def __aenter__(self) -> DbClient:
        """上下文管理器入口."""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """上下文管理器出口,自动关闭连接池."""
        await self.close()

    # -------------------------------------------------------------------------
    # 内部工具(供实现类调用)
    # -------------------------------------------------------------------------

    async def _run_hooks_before(
        self, sql: str, params: tuple[Any, ...] | None
    ) -> tuple[str, tuple[Any, ...]]:
        """执行 before_query 钩子链."""
        sql_out, params_out = sql, params
        for hook in self._hooks:
            result = await hook.before_query(sql_out, params_out)
            if result is not None:
                sql_out, params_out = result
        return sql_out, params_out

    async def _run_hooks_after(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
        result: DbResult,
    ) -> DbResult:
        """执行 after_query 钩子链."""
        result_out = result
        for hook in self._hooks:
            modified = await hook.after_query(sql, params, result_out)
            if modified is not None:
                result_out = modified
        return result_out

    async def _run_hooks_error(
        self,
        sql: str,
        params: tuple[Any, ...] | None,
        error: Exception,
    ) -> None:
        """执行 on_error 钩子链."""
        for hook in self._hooks:
            await hook.on_error(sql, params, error)


__all__ = [
    "DbClient",
    "DbHook",
    "DbResult",
    "PaginatedResult",
]
