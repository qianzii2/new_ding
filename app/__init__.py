# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App 容器, 编排 source + peer + handler + deps.

阶段4: Container + EventBus + TraceStore 全部接入 dispatch 流程.

实现细节见 ``app._container``; 本包自身 ``app.__init__`` 仅做 re-export,
以满足 ruff RUF067 (preview) 对 ``__init__.py`` 的限制.
"""

from __future__ import annotations

import importlib
from typing import Any

from app._container import (
    App,
    AppConfig,
    AppLifecycle,
    AuditConfig,
    HealthConfig,
    LoggingConfig,
    PillarsConfig,
    ResilienceConfig,
)
from app.errors import ConfigLoadError
from corepkg.contracts.commands import CommandRaised
from corepkg.runtime.events import (
    AuditLogRaised,
    HandlerFailed,
    IntentRaised,
    MessageDelivered,
)
from corepkg.runtime.sender import apply_intents
from corepkg.runtime.source import StubSource

__all__ = [
    "App",
    "AppConfig",
    "AppLifecycle",
    "AuditConfig",
    "AuditLogRaised",
    "CommandRaised",
    "ConfigLoadError",
    "HandlerFailed",
    "HealthConfig",
    "IntentRaised",
    "LoggingConfig",
    "MessageDelivered",
    "PillarsConfig",
    "ResilienceConfig",
    "StubSource",
    "apply_intents",
]


def __getattr__(name: str) -> Any:
    """惰性解析可选的 adapter 导出, 避免仅导入 App 时加载 SDK.

    与 ``corepkg.runtime.peer.__getattr__`` 保持对齐: BotInstance / ErpInstance /
    DingtalkToken 三个 SDK 类均通过本模块转发, 调用方无需 import peer 子包.

    Args:
        name: 要解析的属性名.

    Returns:
        从惰性加载模块中取得的属性.

    Raises:
        AttributeError: 当请求的属性不可用时抛出.
    """
    if name in {"BotInstance", "ErpInstance", "DingtalkToken"}:
        return getattr(importlib.import_module("corepkg.runtime.peer"), name)
    msg = f"模块 {__name__!r} 没有属性 {name!r}"
    raise AttributeError(msg)
