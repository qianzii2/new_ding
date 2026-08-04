# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corecore 加速层的工厂与缓存.

内部按 lazy singleton 注册所有加速对象; 业务层只依赖 ``corepkg.contracts.acceleration``.
测试可通过 ``monkeypatch.setattr`` 注入 Python 替身.
"""

from corepkg._accel._singletons import (
    clear_caches,
    get_match_engine,
    get_orchestrator,
    get_trace_serializer,
    get_trace_writer,
)

__all__ = [
    "clear_caches",
    "get_match_engine",
    "get_orchestrator",
    "get_trace_serializer",
    "get_trace_writer",
]
