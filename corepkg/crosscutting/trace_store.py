"""TraceStore - 进程内 trace 落盘到本地 JSONL(D5)。

- begin(env) 自动产生 trace_id。
- record(trace_id, kind=...) 追加步骤。
- end(trace_id) 落盘到 logs/traces/YYYY-MM-DD/{tid}.{eid}.json。

PR-11:DispatchTrace 由 dataclass 升级为 msgspec.Struct;落盘序列化从
``dataclasses.asdict + json.dumps`` 改为 ``msgspec.json.encode``。
record() 接收的 ``intent: dict`` / ``result: dict`` 不变(已被 dump),
保留 TracePillar 接口稳定(INV-7)。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import msgspec

from ..contracts.envelope import Envelope
from ..runtime.ids import new_trace_id
from ..runtime.logging import get_logger

logger = get_logger(__name__)


def _source_to_builtins(source: Any) -> dict[str, Any] | None:
    """SourceRef 是 msgspec.Struct,直接 to_builtins;None 透传。"""
    if source is None:
        return None
    return msgspec.to_builtins(source)


class DispatchTrace(msgspec.Struct, frozen=True, kw_only=True):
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
        return msgspec.json.encode(self).decode("utf-8")


class TraceStore:
    """TracePillar 默认实现。"""

    def __init__(self, root: str = "logs/traces") -> None:
        self._root = Path(root)
        self._active: dict[str, DispatchTrace] = {}

    @property
    def active_count(self) -> int:
        return len(self._active)

    def begin(self, env: Envelope) -> str:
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
        t = self._active.pop(trace_id, None)
        if t is None:
            return
        # DispatchTrace 是 frozen msgspec.Struct;只能在内部重建一个新对象
        # 来写回 duration_ms(避免破坏 frozen 语义)。
        finished = msgspec.structs.replace(
            t,
            duration_ms=int((time.time() - t.received_at) * 1000),
        )
        path = self._root / time.strftime("%Y-%m-%d")
        try:
            path.mkdir(parents=True, exist_ok=True)
            fp = path / f"{finished.trace_id}.{finished.env_id}.json"
            fp.write_text(finished.to_json(), encoding="utf-8")
            logger.debug("trace persisted | %s | %dms", fp, finished.duration_ms)
        except OSError as exc:
            logger.warning("trace 落盘失败 | %s | %s", trace_id, exc)


__all__ = ["DispatchTrace", "TraceStore"]
