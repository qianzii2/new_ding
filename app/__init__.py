# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 容器 - 编排 source + peer + handler + deps.

阶段4:Container + EventBus + TraceStore 全部接入 dispatch 流程.

实现细节见 ``app._container``;本包自身 ``app.__init__`` 仅做 re-export,
以满足 ruff RUF067(preview)对 ``__init__.py`` 的限制.
"""

from __future__ import annotations

import importlib
from typing import Any

from app._container import App
from app._msgspec_serializer import _depth_counter, _dump, _enc_hook
from app.errors import ConfigLoadError
from corepkg.runtime.events import IntentRaised, MessageDelivered
from corepkg.runtime.sender import apply_intents
from corepkg.runtime.source import StubSource

__all__ = [
    "App",
    "ConfigLoadError",
    "IntentRaised",
    "MessageDelivered",
    "StubSource",
    "_depth_counter",
    "_dump",
    "_enc_hook",
    "apply_intents",
]  # 重新暴露给 ``app/_msgspec_serializer`` 中的测试用辅助。


def __getattr__(name: str) -> Any:
    """Lazy resolve optional adapter exports to avoid loading SDKs when only importing App.

    Args:
        name: Attribute name to resolve.

    Returns:
        The requested attribute from the lazily loaded module.

    Raises:
        AttributeError: If the requested attribute is not available.
    """
    if name == "BotInstance":
        return getattr(importlib.import_module("corepkg.runtime.peer"), name)
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
