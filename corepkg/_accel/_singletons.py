# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corecore 加速层的 Python 单例缓存.

所有 P0-P1 的 Rust 加速对象单例缓存都在此注册; 测试可通过 monkeypatch 注入替身.

按项目惯例: 无 Python fallback, corecore 未编译时直接 RuntimeError.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from corepkg.contracts.acceleration import (
    FanOutOrchestratorProtocol,
    MatchEngineProtocol,
    TraceSerializerProtocol,
)

if TYPE_CHECKING:
    pass

_LOCK = threading.Lock()
_MATCH_ENGINE: Any = None
_ORCHESTRATOR: Any = None
_TRACE_SERIALIZER: Any = None
_TRACE_WRITER: Any = None


def get_match_engine() -> MatchEngineProtocol:
    """返回 HandlerMatcher 单例 (从 corecore 导入, 或抛 RuntimeError)."""
    global _MATCH_ENGINE
    if _MATCH_ENGINE is None:
        with _LOCK:
            if _MATCH_ENGINE is None:
                # 延迟导入, 避免 corecore 未编译时整个 corepkg 导入失败.
                from corecore import HandlerMatcher

                _MATCH_ENGINE = HandlerMatcher()
    return _MATCH_ENGINE  # type: ignore[return-value]


def get_orchestrator() -> FanOutOrchestratorProtocol:
    """返回 IntentOrchestrator 单例."""
    global _ORCHESTRATOR
    if _ORCHESTRATOR is None:
        with _LOCK:
            if _ORCHESTRATOR is None:
                from corecore import IntentOrchestrator

                _ORCHESTRATOR = IntentOrchestrator()
    return _ORCHESTRATOR  # type: ignore[return-value]


def get_trace_serializer() -> TraceSerializerProtocol:
    """返回 TraceSerializer 单例 (encode_intents / encode_send_result)."""
    global _TRACE_SERIALIZER
    if _TRACE_SERIALIZER is None:
        with _LOCK:
            if _TRACE_SERIALIZER is None:
                from corecore import trace_serde as _ts

                _TRACE_SERIALIZER = _ts
    return _TRACE_SERIALIZER  # type: ignore[return-value]


def get_trace_writer(root: str) -> Any:
    """返回 TraceWriter 单例."""
    global _TRACE_WRITER
    if _TRACE_WRITER is None:
        with _LOCK:
            if _TRACE_WRITER is None:
                from corecore import TraceWriter

                _TRACE_WRITER = TraceWriter(root)
    return _TRACE_WRITER


def clear_caches() -> None:
    """清空所有单例缓存 (仅用于测试)."""
    global _MATCH_ENGINE, _ORCHESTRATOR, _TRACE_SERIALIZER, _TRACE_WRITER
    _MATCH_ENGINE = None
    _ORCHESTRATOR = None
    _TRACE_SERIALIZER = None
    _TRACE_WRITER = None


__all__ = [
    "FanOutOrchestratorProtocol",
    "MatchEngineProtocol",
    "TraceSerializerProtocol",
    "clear_caches",
    "get_match_engine",
    "get_orchestrator",
    "get_trace_serializer",
    "get_trace_writer",
]
