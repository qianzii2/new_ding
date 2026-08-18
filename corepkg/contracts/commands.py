# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CommandBus — 进程内命令总线..

设计:
- Command 是冻结 msgspec.Struct 子类的基类,handler 注册到 bus.
- bus.dispatch(cmd) 调用 handler,handler 返回 list[Intent].
- 与 EventBus(D1 事件流)解耦:Command 是命令式,Event 是观察式.
- 与 Intent 关系:Intent.payload["command"] = cmd 是转换点,
  handler return RaiseCommand(cmd) -> App 阶段 7 后转 bus.dispatch(cmd).

CancelOrder 是骨架示例(handler 由业务方注册); 业务方应该在 features/
下派生自己的 Command 子类, 不直接依赖 corepkg 里的示例.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

import msgspec

from .intent import Intent

# 注: contracts 层自述"不依赖 runtime", 故用标准 logging 而非
# corepkg.runtime.logging.get_logger, 避免 contracts -> runtime 的分层违规.
# CommandBus 的日志(debug/exception)不在 dispatch trace 链路上, 标准 logging 足够.
logger = logging.getLogger(__name__)


class Command(msgspec.Struct, frozen=True, kw_only=True):
    """命令基类. 子类添加 typed 字段."""

    kind: str = ""
    trace_id: str = ""


class CancelOrder(Command, frozen=True, kw_only=True):
    """示例命令: 取消订单. 仅用于测试 CommandBus 行为.

    业务方应派生自己的 Command 子类并放到 features/ 下, 不要直接依赖
    corepkg 里的示例.
    """

    kind: str = "cancel_order"
    order_id: str = ""
    reason: str = ""


class CommandRaised(msgspec.Struct, frozen=True, kw_only=True):
    """PR-15: EventBus 发布的事件 (handler return 了 RaiseCommand Intent 时)."""

    command_kind: str
    command_id: str = ""
    trace_id: str = ""


CommandHandler = Callable[[Command], Awaitable[list[Intent]]]


class CommandBus:
    """异步命令分发总线, 初始不包含任何命令处理器."""

    def __init__(self) -> None:
        # key 用 type(cmd) 而不是 cmd.kind, 避免跨模块 kind 字符串拼写错.
        self._handlers: dict[type, CommandHandler] = {}

    def subscribe(self, cmd_type: type[Command], handler: CommandHandler) -> None:
        """注册命令 handler.

        Args:
            cmd_type: 命令类型.
            handler: 处理函数.

        Raises:
            ValueError: 如果该命令类型已被订阅（防止意外覆盖）。
        """
        if cmd_type in self._handlers:
            msg = f"CommandBus 重复订阅 | type={cmd_type.__name__}"
            raise ValueError(msg)
        self._handlers[cmd_type] = handler
        logger.debug(
            "CommandBus subscribe | type=%s | handler=%s",
            cmd_type.__name__,
            getattr(handler, "__qualname__", repr(handler)),
        )

    def subscribed(self, cmd_type: type) -> bool:
        """判断命令类型是否已被订阅.

        Args:
            cmd_type: 命令类型.

        Returns:
            bool: 是否已注册.
        """
        return cmd_type in self._handlers

    async def dispatch(self, cmd: Command) -> list[Intent]:
        """派发命令; 返回 handler 产生的 Intent 列表.

        未注册类型时返回空列表 (默认 skip, 与 plan 一致).
        handler 抛异常时: 记录 ``trace_id`` + ``cmd.kind`` 并返回空列表,
        **不** 重新抛出. 命令处理器失败不应该让 envelope 主路径崩溃,
        上游通过 ``logger.error`` 日志 + ``cmd.kind`` 关联定位.

        设计取舍 (历史教训): 早期实现尝试重新 raise, 结果在 ``app._container``
        里一个命令失败会让整个 envelope dispatch 终止, 副作用过大. 当前契约:
        - handler 失败 -> 日志 + 返回 []
        - 调用方可以用 ``cmd.kind`` 在 ``_emit(CommandRaised(...))`` 前做埋点

        Args:
            cmd: 待派发的命令实例.

        Returns:
            list[Intent]: handler 产生的 Intent 列表; 未注册返回空列表.
        """
        handler = self._handlers.get(type(cmd))
        if handler is None:
            logger.debug(
                "CommandBus 未订阅 | type=%s | kind=%s",
                type(cmd).__name__,
                cmd.kind,
            )
            return []
        try:
            return await handler(cmd)
        except Exception:
            logger.exception(
                "CommandBus handler 异常 | type=%s | kind=%s | trace_id=%s",
                type(cmd).__name__,
                cmd.kind,
                cmd.trace_id,
            )
            return []

    def handler_count(self) -> int:
        """返回已注册的 handler 数量.

        Returns:
            int: handler 数量.
        """
        return len(self._handlers)


__all__ = [
    "CancelOrder",
    "Command",
    "CommandBus",
    "CommandHandler",
    "CommandRaised",
]
