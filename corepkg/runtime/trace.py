"""trace_id 上下文。

ContextVar 在 asyncio 中随任务切片/await 跨线程传播，是跨 await 跟踪的可靠手段。
所有日志通过 current_trace_id() 拿到当前绑定值。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any

_trace_var: ContextVar[str] = ContextVar("app_trace_id", default="-")


class TraceContext:
    """trace_id 生命周期管理器。"""

    def use(self, trace_id: str) -> "_Use":
        return _Use(trace_id)

    def current(self) -> str:
        return _trace_var.get()


class _Use:
    def __init__(self, trace_id: str) -> None:
        self._trace_id = trace_id
        self._token: Token[str] | None = None

    def __enter__(self) -> "_Use":
        self._token = _trace_var.set(self._trace_id)
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self._token is not None:
            try:
                _trace_var.reset(self._token)
            except (LookupError, ValueError):
                pass
            self._token = None


def current_trace_id() -> str:
    """获取当前绑定的 trace_id，未绑定时返回 '-'。"""
    return _trace_var.get()


def set_trace_id(trace_id: str) -> Token[str]:
    """显式 set，调用方负责 reset。"""
    return _trace_var.set(trace_id)


def reset_trace_id(token: Token[str]) -> None:
    try:
        _trace_var.reset(token)
    except (LookupError, ValueError):
        pass


__all__ = ["TraceContext", "current_trace_id", "set_trace_id", "reset_trace_id"]
