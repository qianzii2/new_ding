# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""config_loader 解析用的工厂函数.

等价于原 ``application/factories.py``, 默认内存实现. 生产用 DB repository 替换.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from features.order.usecase import OrderUseCase
    from features.schedule.usecase import ScheduleUseCase


def make_order_usecase() -> OrderUseCase:
    """默认内存实现. 生产用 DB repository 替换.

    Returns:
        OrderUseCase: 默认内存实现.
    """
    from features.order.repository import InMemoryOrderRepository
    from features.order.usecase import OrderUseCase

    return OrderUseCase(InMemoryOrderRepository())


def make_schedule_usecase() -> ScheduleUseCase:
    """默认内存实现. 生产用 DB repository 替换.

    Returns:
        ScheduleUseCase: 默认内存实现.
    """
    from features.schedule.repository import InMemoryScheduleRepository
    from features.schedule.usecase import ScheduleUseCase

    return ScheduleUseCase(InMemoryScheduleRepository())


__all__ = ["make_order_usecase", "make_schedule_usecase"]
