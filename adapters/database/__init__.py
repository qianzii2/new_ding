# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Database — 线上数据库查询适配器.

用于查询已存在的业务数据库（如 MySQL/PostgreSQL/Oracle 等）。

实现:
    - base.py       : 抽象基类
    - mysql_impl.py : MySQL 实现（占位）
    - postgresql_impl.py: PostgreSQL 实现（占位）
"""

from adapters.database.base import DbClient, DbResult

__all__ = [
    "DbClient",
    "DbResult",
]
