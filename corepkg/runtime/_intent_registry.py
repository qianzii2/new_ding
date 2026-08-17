# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 分发表 (手动 dict-based dispatch).

使用 MRO 查找 + dict 注册表, 替代 functools.singledispatch.
Python 3.12 中 ``@singledispatch`` 应用于 ``async def`` 时,
``dispatch_fn(...)`` 会直接返回 coroutine 而非 await 后的值,
这破坏了 ``await dispatch_fn(...)`` 的预期语义.

解决方案: 用 ``_register(cls, handler)`` 做手动分派,
每个 handler 是 ``async def``, 调用方 ``await`` 即可.

注册 API: ``@register(IntentClass)`` (装饰器形式) 或 ``register(IntentClass)(handler)``
两种方式均可, 内部实现用 callable class 统一处理.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Coroutine

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Target
    from corepkg.contracts.intent import Intent

IntentHandler = Callable[[Any, "Intent", "Target | None"], Coroutine[Any, Any, Any]]

# 全局注册表
_REGISTRY: dict[type, IntentHandler] = {}


def _register(cls: type, handler: IntentHandler) -> None:
    """注册 Intent 类型 -> handler."""
    _REGISTRY[cls] = handler


class Register:
    """可调用对象: 支持装饰器形式 ``@register(XxxIntent)`` 和函数形式 ``register(XxxIntent)(handler)``."""

    def __init__(self, cls: type) -> None:
        self._cls = cls

    def __call__(self, handler: IntentHandler) -> IntentHandler:
        _REGISTRY[self._cls] = handler
        return handler


# 导出为可调用类, 使 ``@register(IntentClass)`` 和 ``register(IntentClass)(handler)`` 均可用
register = Register  # type: ignore[assignment,misc]


async def dispatch_intent(
    peer: Any,
    intent: Intent,
    target: Target | None,  # type: ignore[name-defined]
) -> Any:
    """根据 intent 类型自动分派到已注册的 handler.

    使用 MRO (Method Resolution Order) 查找最近的注册 handler,
    兜底到默认 handler (返回 True).
    """
    for cls in type(intent).__mro__:
        if cls in _REGISTRY:
            handler = _REGISTRY[cls]
            return await handler(peer, intent, target)
    # 默认: 非发送类 Intent 不走 peer
    return True


__all__ = ["dispatch_intent", "register", "IntentHandler", "init_registry"]


def init_registry() -> None:
    """触发所有 @register 装饰器执行, 注册 Intent handler 到分发表.

    必须在 sender.py 模块加载时调用一次, 确保 31 个 Intent handler
    全部注册到 dispatch_intent 分发表. 历史实现使用副作用导入
    ``from corepkg.runtime import _intent_handlers  # noqa: F401``
    隐式触发, 现改为显式函数调用以消除隐式依赖.
    """
    from corepkg.runtime import _intent_handlers  # noqa: F401
