# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""trace_id 上下文.

ContextVar 在 asyncio 中随任务切片/await 跨线程传播, 是跨 await 跟踪的可靠手段.
所有日志通过 current_trace_id() 拿到当前绑定值.
"""

from __future__ import annotations

import contextlib
from contextvars import ContextVar, Token
from typing import Self

_trace_var: ContextVar[str] = ContextVar("app_trace_id", default="-")


class TraceContext:
    """trace_id 生命周期管理器."""

    @staticmethod
    def use(trace_id: str) -> _Use:
        """绑定 trace_id 到当前上下文.

        Args:
            trace_id: trace ID.

        Returns:
            _Use: 上下文管理器.
        """
        return _Use(trace_id)

    @staticmethod
    def current() -> str:
        """获取当前绑定的 trace_id.

        Returns:
            str: 当前 trace_id.
        """
        return _trace_var.get()


class _Use:
    def __init__(self, trace_id: str) -> None:
        self._trace_id = trace_id
        self._token: Token[str] | None = None

    def __enter__(self) -> Self:
        """绑定 trace_id 到上下文.

        Returns:
            Self: self.
        """
        self._token = _trace_var.set(self._trace_id)
        return self

    def __exit__(self, *_exc: object) -> None:
        """退出上下文, 重置 trace_id."""
        if self._token is not None:
            with contextlib.suppress(LookupError, ValueError):
                _trace_var.reset(self._token)
            self._token = None


def current_trace_id() -> str:
    """获取当前绑定的 trace_id, 未绑定时返回 '-'.

    Returns:
        str: 当前 trace_id.
    """
    return _trace_var.get()


def set_trace_id(trace_id: str) -> Token[str]:
    """显式 set, 调用方负责 reset.

    Args:
        trace_id: trace ID.

    Returns:
        Token[str]: 可用于 reset 的 token.
    """
    return _trace_var.set(trace_id)


def reset_trace_id(token: Token[str]) -> None:
    """重置 trace_id.

    Args:
        token: set_trace_id 返回的 token.

    注意: ContextVar Token 只能使用一次。如果 token 已被使用，忽略错误。
    """
    try:
        _trace_var.reset(token)
    except (LookupError, ValueError, RuntimeError):
        # LookupError: ContextVar 不存在
        # ValueError: token 无效
        # RuntimeError: Token 已被使用过
        pass


__all__ = ["TraceContext", "current_trace_id", "reset_trace_id", "set_trace_id"]
