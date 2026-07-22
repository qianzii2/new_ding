# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Scheduler — 定时任务适配器.

Protocol:
    - EventStream (corepkg.runtime.ports)

实现:
    - base.py  : 抽象基类
    - tick.py : 本地 HH:MM 定时触发器
"""

from adapters.scheduler.tick import TickSource, TickSpec

__all__ = [
    "TickSource",
    "TickSpec",
]
