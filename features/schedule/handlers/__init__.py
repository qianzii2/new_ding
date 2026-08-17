# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""schedule feature 的 handler 模块集合.

当 YAML 配置中 handler 引用为 ``features.schedule.handlers`` (无 ``:object`` 后缀)
时, ``config_loader._handlers_from_reference`` 会读取本模块的 ``HANDLERS`` 列表.
"""

from features.schedule.handlers import oncall as oncall_mod
from features.schedule.handlers import swap as swap_mod
from features.schedule.handlers import urgent as urgent_mod

# 供 config_loader 使用的显式 handler 列表
HANDLERS = [
    oncall_mod.oncall_today,
    swap_mod.swap,
    urgent_mod.urgent,
]

__all__ = ["HANDLERS", "oncall_mod", "swap_mod", "urgent_mod"]