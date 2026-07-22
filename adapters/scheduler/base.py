# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Scheduler 抽象基类.

定义定时任务相关 Protocol，供 scheduler 模块实现。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from corepkg.runtime.ports import EventStream

__all__: list[str] = []
