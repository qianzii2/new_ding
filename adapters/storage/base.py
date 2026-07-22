# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Storage 协议抽象基类.

定义本地存储相关 Protocol，供 storage 模块实现。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from corepkg.runtime.ports import Cache, Storage

# re-export protocols for type hints
__all__: list[str] = []
