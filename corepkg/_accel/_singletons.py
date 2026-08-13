# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corecore 加速层的 Python 单例缓存.

所有 P0-P1 的 Rust 加速对象单例缓存都在此注册; 测试可通过 monkeypatch 注入替身.

按项目惯例: 无 Python fallback, corecore 未编译时直接 RuntimeError.

# --------------------------------------------------------------------------
# 类级 vs 模块级单例 (2026-08 加注, 防止后续与 A13 误判混淆)
# --------------------------------------------------------------------------
#
# 状态: 这里 *故意* 用模块级 (``_LOCK`` + 三个 ``_XXX: Any = None`` 顶层变量
#       + 一个 ``_TRACE_WRITERS: dict[root, Any]``), *不是* 类级字段.
#       这是单例模式标准实现, 不需要像 A13 那样修. TraceWriter 例外: 它内部绑定
#       落盘根目录, 因此按 root 分组缓存 (每个 root 一个实例), 而非全局单例.
#
# 不会污染的原因:
#   - 各变量都被 ``_LOCK`` 保护;``get_match_engine()`` 内部先检查 None,
#     再加锁, double-check 防 race. 这是惯用单例, 与类层级 field 不同.
#   - 这些是 module-level globals, 故意 "单实例" —— 整个进程共享同一个
#     Rust 加速对象, 与 ``EnvelopeSerializer`` 的多实例场景不同.
#   - 模块级变量 ``_LOCK`` 用 ``threading.Lock()``, 而非 classmethod 上的
#     self.lock, 因为 HandlerMatcher 内部可能有 Rust 端锁, 这一层 Python
#     锁仅防止 *重复创建* 重型 Rust 对象, 不参与业务并行.
#
# 与 ``EnvelopeSerializer._fb_available`` (A13) 不同点:
#   - 这里是 module-global, 但被 ``_LOCK`` 保护, 永远不会两个线程同时创建
#     第二个 HandlerMatcher.
#   - ``EnvelopeSerializer`` 是 *可能多实例* 的 dataclass, 类级字段改动
#     会跨实例污染; 这里单例场景, "唯一性" 正是设计意图.
#
# 结论: 不要因为 "又在用全局变量" 就重构成 dataclass 单例. 这是合理 cache.
# --------------------------------------------------------------------------
"""

from __future__ import annotations

import threading
from typing import Any

from corepkg.contracts.acceleration import (
    FanOutOrchestratorProtocol,
    MatchEngineProtocol,
    TraceSerializerProtocol,
)

_LOCK = threading.Lock()
_MATCH_ENGINE: Any = None
_ORCHESTRATOR: Any = None
_TRACE_SERIALIZER: Any = None
# TraceWriter 按 root 分组缓存: TraceWriter 内部绑定落盘根目录, 不同 root 必须对应
# 不同实例, 否则第二次调用不同 root 会返回第一次的实例, 把 trace 写进错误目录.
_TRACE_WRITERS: dict[str, Any] = {}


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
    """返回按 ``root`` 分组的 TraceWriter 单例.

    每个 root 对应一个 TraceWriter 实例 (TraceWriter 内部绑定落盘根目录);
    同一 root 复用, 不同 root 各自独立. 修复历史 bug: 早期用全局单例
    ``_TRACE_WRITER`` 缓存第一个实例, 第二次调用不同 root 会返回第一次的
    实例, 导致 trace 被写进错误目录.
    """
    writer = _TRACE_WRITERS.get(root)
    if writer is None:
        with _LOCK:
            writer = _TRACE_WRITERS.get(root)
            if writer is None:
                from corecore import TraceWriter

                writer = TraceWriter(root)
                _TRACE_WRITERS[root] = writer
    return writer


def clear_caches() -> None:
    """清空所有单例缓存 (仅用于测试)."""
    global _MATCH_ENGINE, _ORCHESTRATOR, _TRACE_SERIALIZER
    _MATCH_ENGINE = None
    _ORCHESTRATOR = None
    _TRACE_SERIALIZER = None
    _TRACE_WRITERS.clear()


__all__ = [
    "clear_caches",
    "get_match_engine",
    "get_orchestrator",
    "get_trace_serializer",
    "get_trace_writer",
]
