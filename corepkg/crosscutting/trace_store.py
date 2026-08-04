# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TraceStore - 进程内 trace 落盘到本地 JSONL (D5).

- begin(env) 自动产生 trace_id.
- record(trace_id, kind=...) 追加步骤.
- end(trace_id) 落盘到 logs/traces/YYYY-MM-DD/{tid}.{eid}.json.

PR-11: DispatchTrace 由 dataclass 升级为 msgspec.Struct; 落盘序列化从
``dataclasses.asdict + json.dumps`` 改为 ``msgspec.json.encode``.

PR-20 采样策略:
- 支持概率采样 (sample_rate)
- 错误必留 (always_keep_errors): 即使被采样丢弃,发生错误的 trace 仍会落盘
- 采样统计: 每 N 条输出一次采样率

P1-A: _persist() 改用 corecore.TraceWriter (Rust) 替代 Python 逐文件 write_text,
每 1000 条 / 1 秒 flush 一次, 避免 Python 逐文件 syscall 瓶颈.
"""

from __future__ import annotations

import random
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import msgspec

from corepkg._accel import get_trace_writer
from corepkg.runtime.ids import new_trace_id
from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

    from corepkg.contracts.envelope import Envelope

logger = get_logger(__name__)


# =============================================================================
# 辅助函数
# =============================================================================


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


# =============================================================================
# DispatchTrace
# =============================================================================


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


# =============================================================================
# TraceStore
# =============================================================================


class _TraceStore:
    """TracePillar 默认实现.

    支持采样策略:
    - sample_rate: 采样率 (0.0-1.0),默认 1.0 全采样
    - always_keep_errors: 是否始终保留错误 trace,默认 True
    - rng: 可注入的随机数生成器,用于测试

    P1-A: _persist() 使用 corecore.TraceWriter (Rust) 节流 flush,
    替代 Python 逐文件 write_text, 每 1000 条 flush 一次.

    Args:
        root: 落盘根目录.
        today: 返回 ``YYYY-MM-DD`` 日期字符串的可调用对象; 用于决定落盘子目录.
            默认 :func:`time.strftime` ``("%Y-%m-%d")``. 测试可通过注入固定值来
            避免对"运行当天日期"的隐式依赖.
        sample_rate: 采样率 (0.0-1.0),默认 1.0 全采样.
        always_keep_errors: 是否始终保留错误 trace,默认 True.
        rng: 可注入的随机数生成器,用于测试.
    """

    def __init__(
        self,
        root: str = "logs/traces",
        today: Callable[[], str] | None = None,
        *,
        sample_rate: float = 1.0,
        always_keep_errors: bool = True,
        rng: random.Random | None = None,
    ) -> None:
        self._root = Path(root)
        self._active: dict[str, DispatchTrace] = {}
        self._today: Callable[[], str] = today if today is not None else _default_today

        # 采样配置
        self._sample_rate = sample_rate
        self._always_keep_errors = always_keep_errors
        self._rng = rng or random.Random()

        # 采样统计
        self._sampled_count = 0
        self._dropped_count = 0
        self._error_count = 0
        self._total_count = 0
        self._stats_interval = 100  # 每 100 条输出一次统计

        # P1-A: Rust TraceWriter 单例 (按 root 分组, 首次 _persist 时初始化)
        self._trace_writer: Any = None

    @property
    def active_count(self) -> int:
        """返回当前活跃 trace 数量.

        Returns:
            int: 活跃 trace 数量.
        """
        return len(self._active)

    @property
    def sample_rate(self) -> float:
        """当前采样率."""
        return self._sample_rate

    @property
    def sampling_stats(self) -> dict[str, float | int]:
        """采样统计信息."""
        total = self._sampled_count + self._dropped_count
        return {
            "total": total,
            "sampled": self._sampled_count,
            "dropped": self._dropped_count,
            "errors": self._error_count,
            "actual_rate": self._sampled_count / total if total > 0 else 0.0,
        }

    def _should_persist(self, trace: DispatchTrace) -> bool:
        """决定是否落盘.

        采样决策规则:
        1. 有错误 -> 100% 保留 (always_keep_errors)
        2. 按采样率决定

        Args:
            trace: 待检查的 trace.

        Returns:
            True 表示应该落盘, False 表示丢弃.
        """
        self._total_count += 1

        # 规则 1: 错误必留
        if self._always_keep_errors and trace.errors:
            self._error_count += 1
            self._sampled_count += 1  # 错误保留也计入采样
            return True

        # 规则 2: 全采样模式
        if self._sample_rate >= 1.0:
            return True

        # 规则 3: 按概率采样
        should_persist = self._rng.random() < self._sample_rate

        if should_persist:
            self._sampled_count += 1
        else:
            self._dropped_count += 1

        # 定期输出统计
        if self._total_count % self._stats_interval == 0:
            total = self._sampled_count + self._dropped_count
            actual_rate = self._sampled_count / total if total > 0 else 0.0
            logger.debug(
                "trace sampling stats "
                "| total=%d | sampled=%d | dropped=%d | errors=%d | actual_rate=%.2f",
                total,
                self._sampled_count,
                self._dropped_count,
                self._error_count,
                actual_rate,
            )

        return should_persist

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

        # 采样决策
        if not self._should_persist(t):
            logger.debug(
                "trace sampled out | %s | errors=%d",
                trace_id,
                len(t.errors),
            )
            return

        # 计算耗时并落盘
        finished = msgspec.structs.replace(
            t,
            duration_ms=int((time.time() - t.received_at) * 1000),
        )
        self._persist(finished)

    def _persist(self, trace: DispatchTrace) -> None:
        """持久化 trace 到磁盘.

        P1-A: 使用 corecore.TraceWriter (Rust) 节流 flush,
        每 1000 条强制 flush 一次, 替代 Python 逐文件 write_text.

        Args:
            trace: 已完成的 trace.
        """
        # 懒加载 Rust writer 单例 (避免 corecore 未编译时 App 启动失败)
        if self._trace_writer is None:
            self._trace_writer = get_trace_writer(str(self._root))

        try:
            # trace 对象 → JSON bytes (走 Rust encode, 避免 msgspec.to_builtins Python 遍历)
            from corepkg._accel import get_trace_serializer
            serializer = get_trace_serializer()
            payload = serializer.encode_intents([msgspec.to_builtins(trace)])
            self._trace_writer.write(trace.trace_id, trace.env_id, payload)
            logger.debug("trace persisted (rust) | %s | %dms", trace.trace_id, trace.duration_ms)
        except Exception as exc:
            # Rust 写入失败 (理论上不应发生, 但防御性捕获)
            logger.warning("trace 落盘失败 | %s | %s", trace.trace_id, exc)
            # 回退到 Python 路径 (仅在 Rust 失败时)
            self._persist_python_fallback(trace)

    def _persist_python_fallback(self, trace: DispatchTrace) -> None:
        """Python 回退路径: 直接 write_text.

        仅在 Rust TraceWriter 异常时触发, 正常情况下不执行.

        Args:
            trace: 已完成的 trace.
        """
        path = self._root / self._today()
        try:
            path.mkdir(parents=True, exist_ok=True)
            fp = path / f"{trace.trace_id}.{trace.env_id}.json"
            fp.write_text(trace.to_json(), encoding="utf-8")
        except OSError as exc2:
            logger.warning("trace 回退落盘也失败 | %s | %s", trace.trace_id, exc2)


TraceStore = _TraceStore


__all__ = ["DispatchTrace", "TraceStore"]
