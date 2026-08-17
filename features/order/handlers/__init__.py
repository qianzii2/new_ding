# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""order feature 的 handler 模块集合.

当 YAML 配置中 handler 引用为 ``features.order.handlers`` (无 ``:object`` 后缀)
时, ``config_loader._handlers_from_reference`` 会读取本模块的 ``HANDLERS`` 列表.
"""

from features.order.handlers import help as help_mod
from features.order.handlers import issue as issue_mod
from features.order.handlers import query as query_mod
from features.order.handlers import submit as submit_mod

# 供 config_loader 使用的显式 handler 列表
HANDLERS = [
    help_mod.order_help,
    issue_mod.order_issue,
    query_mod.order_query,
    submit_mod.order_submit_handler,
]

__all__ = ["HANDLERS", "help_mod", "issue_mod", "query_mod", "submit_mod"]
