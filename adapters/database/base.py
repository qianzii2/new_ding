# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Database 协议抽象基类.

定义数据库客户端 Protocol，供 database 模块实现。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class DbResult:
    """数据库查询结果."""

    rows: list[dict[str, Any]]
    columns: list[str]
    affected_rows: int = 0


class DbClient(ABC):
    """数据库客户端抽象基类.

    实现类需支持:
    - 同步/异步查询
    - 连接池管理
    - 事务支持
    """

    @abstractmethod
    async def query(self, sql: str, params: tuple[Any, ...] | None = None) -> DbResult:
        """执行查询.

        Args:
            sql: SQL 语句.
            params: 参数元组.

        Returns:
            DbResult: 查询结果.
        """
        ...

    @abstractmethod
    async def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> int:
        """执行 DML 语句.

        Args:
            sql: SQL 语句.
            params: 参数元组.

        Returns:
            int: 影响行数.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """关闭连接池."""
        ...
