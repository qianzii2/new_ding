# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康状态枚举 (独立模块).

独立于 ``health_monitor`` 单独定义, 以打破 ``events.py`` 与
``health_monitor.py`` 之间的循环依赖:

    events.py --import--> health_status.py <--import-- health_monitor.py
                          (无循环)

历史: HealthStatus 曾定义在 ``health_monitor.py`` 中, 导致 events.py 顶部
``from corepkg.runtime.health_monitor import HealthStatus`` 与
health_monitor.py 方法体内 ``from corepkg.runtime.events import ...`` 形成
循环依赖, 被迫在 health_monitor 方法体内用局部 import 绕过 (苟且).
抽离后两者都从本模块 import, 循环打破, 局部 import 得以顶部化.
"""

from __future__ import annotations

from enum import StrEnum


class HealthStatus(StrEnum):
    """节点健康状态.

    使用 ``StrEnum`` 是为了:
    1. ``.value`` 直接是字符串, 可序列化到 JSON / 日志 / 跨进程传输
    2. 与 monitoring 侧统一类型
    3. 字符串值 = 名字, 避免 ``Enum`` 的 ``.value`` 是 ``auto()`` 整数需要二次转换
    """

    ALIVE = "ALIVE"  # 正常
    SUSPICIOUS = "SUSPICIOUS"  # 可疑 (φ > 阈值的一半)
    DEAD = "DEAD"  # 死亡 (φ > 阈值)
    UNKNOWN = "UNKNOWN"  # 未知 (未收到过心跳)


__all__ = ["HealthStatus"]
