# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TraceStore - 进程内 trace 落盘到本地 JSONL (D5).

- begin(env) 自动产生 trace_id.
- record(trace_id, kind=...) 追加步骤.
- end(trace_id) 落盘到 logs/traces/YYYY-MM-DD/{tid}.{eid}.json.

PR-11: DispatchTrace 由 dataclass 升级为 msgspec.Struct; 落盘序列化从
``dataclasses.asdict + json.dumps`` 改为 ``msgspec.json.encode``.
record() 接收的 ``intent: dict`` / ``result: dict`` 不变 (已被 dump),
保留 TracePillar 接口稳定 (INV-7).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import msgspec

from corepkg.runtime.ids import new_trace_id
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.contracts.envelope import Envelope

logger = get_logger(__name__)


def _default_today() -> str:
    """默认日期源: 返回 ``time.strftime("%Y-%m-%d")``.

    单独抽出便于测试 monkeypatch 与注入点替换.

    Returns:
        str: ``YYYY-MM-DD`` 形式的本地日期串.
    """
    return time.strftime("%Y-%m-%d")


def _source_to_builtins(source: Any) -> dict[str, Any] | None:
    """把 SourceRef 转成 builtin dict; None 透传.

    Args:
        source: msgspec.Struct 实例或 None.

    Returns:
        builtin dict, 或 None.
    """
    if source is None:
        return None
    return msgspec.to_builtins(source)


class DispatchTrace(msgspec.Struct, frozen=True, kw_only=True):
    """一次 envelope 的完整 trace 记录."""

    trace_id: str
    env_id: str
    env_type: str
    source: dict[str, Any] | None
    text: str
    received_at: float

    matched_specs: list[str] = msgspec.field(default_factory=list)
    intents: list[dict[str, Any]] = msgspec.field(default_factory=list)
    actual_sends: list[dict[str, Any]] = msgspec.field(default_factory=list)
    errors: list[str] = msgspec.field(default_factory=list)

    duration_ms: int = 0

    def to_json(self) -> str:
        """序列化为 JSON 字符串.

        Returns:
            str: UTF-8 编码的 JSON 字符串.
        """
        return msgspec.json.encode(self).decode("utf-8")


class _TraceStore:
    """TracePillar 默认实现.

    Args:
        root: 落盘根目录.
        today: 返回 ``YYYY-MM-DD`` 日期字符串的可调用对象; 用于决定落盘子目录.
            默认 :func:`time.strftime` ``("%Y-%m-%d")``. 测试可通过注入固定值来
            避免对"运行当天日期"的隐式依赖.
    """

    def __init__(
        self,
        root: str = "logs/traces",
        today: Callable[[], str] | None = None,
    ) -> None:
        self._root = Path(root)
        self._active: dict[str, DispatchTrace] = {}
        self._today: Callable[[], str] = today if today is not None else _default_today

    @property
    def active_count(self) -> int:
        """返回当前活跃 trace 数量.

        Returns:
            int: 活跃 trace 数量.
        """
        return len(self._active)

    def begin(self, env: Envelope) -> str:
        """开启一次 trace.

        Args:
            env: 待追踪的 envelope; 若已有 trace_id 沿用, 否则生成新 trace_id.

        Returns:
            str: trace_id.
        """
        tid = env.trace_id or new_trace_id()
        self._active[tid] = DispatchTrace(
            trace_id=tid,
            env_id=env.id,
            env_type=env.type or "",
            source=_source_to_builtins(env.source),
            text=env.text or "",
            received_at=time.time(),
        )
        return tid

    def record(self, trace_id: str, *, kind: str, **kw: Any) -> None:
        """记录一次 trace 步骤.

        Args:
            trace_id: trace 标识.
            kind: 步骤类型 (match/intent/send_result/error).
            **kw: 步骤附加数据, 必须包含对应 kind 所需字段.
        """
        t = self._active.get(trace_id)
        if t is None:
            return
        if kind == "match":
            t.matched_specs.append(kw["spec"])
        elif kind == "intent":
            t.intents.append(kw["intent"])
        elif kind == "send_result":
            t.actual_sends.append(kw["result"])
        elif kind == "error":
            t.errors.append(kw["error"])

    def end(self, trace_id: str) -> None:
        """结束 trace 并落盘.

        Args:
            trace_id: trace 标识.
        """
        t = self._active.pop(trace_id, None)
        if t is None:
            return
        # DispatchTrace 是 frozen msgspec.Struct; 只能在内部重建一个新对象
        # 来写回 duration_ms (避免破坏 frozen 语义).
        finished = msgspec.structs.replace(
            t,
            duration_ms=int((time.time() - t.received_at) * 1000),
        )
        path = self._root / self._today()
        try:
            path.mkdir(parents=True, exist_ok=True)
            fp = path / f"{finished.trace_id}.{finished.env_id}.json"
            fp.write_text(finished.to_json(), encoding="utf-8")
            logger.debug("trace persisted | %s | %dms", fp, finished.duration_ms)
        except OSError as exc:
            logger.warning("trace 落盘失败 | %s | %s", trace_id, exc)


TraceStore = _TraceStore


__all__ = ["DispatchTrace", "TraceStore"]
