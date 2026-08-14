# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corecore 加速层的 Protocol 抽象.

所有 P0-P1 改造点在此声明 Protocol, 业务侧只依赖 Protocol,
内部走 Rust; 测试可通过 monkeypatch.setattr 注入 Python 替身.

按项目惯例: 无 Python fallback, corecore 未编译时直接 RuntimeError.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Sequence


@runtime_checkable
class MatchEngineProtocol(Protocol):
    """Handler 匹配引擎抽象.

    Python 实现用于测试; 生产走 corecore.HandlerMatcher (Rust).
    """

    def compile_spec(
        self,
        spec_id: int,
        rule_groups: Sequence[Sequence[dict]],
        *,
        sources: Sequence[str] | None = None,
        source_names: Sequence[str] | None = None,
    ) -> None:
        """编译一个 HandlerSpec, 把它的规则挂到引擎上.

        Args:
            spec_id: Python 侧 HandlerSpec 的唯一 id (即 id(spec)).
            rule_groups: 规则以 DNF 组织: 外层 list 是 OR, 每个内层 list 是 AND,
                元素为 rule dict, 含 kind 字段:
                - keyword: {"kind": "keyword", "keywords": [...], "case_sensitive": bool}
                - regex: {"kind": "regex", "pattern": str}
                - type: {"kind": "type", "type_pattern": str}
                - msg_kind: {"kind": "msg_kind", "msg_kinds": [...]}
                (source 规则经 sources/source_names 参数传入, 不在 rule dict 里)
            sources: 允许的 source.kind 列表.
            source_names: 允许的 source.name 列表.
        """
        ...

    def match_envelope(
        self,
        text: str,
        type_: str,
        *,
        msg_kind: str | None = None,
        source_kind: str | None = None,
        source_name: str | None = None,
    ) -> list[int]:
        """匹配一条 Envelope, 返回命中 spec_id 列表 (不含 capture groups)."""
        ...

    def match_envelope_with_capture(
        self,
        text: str,
        type_: str,
        *,
        msg_kind: str | None = None,
        source_kind: str | None = None,
        source_name: str | None = None,
    ) -> list[tuple[int, list[str], str, list[tuple[int, int]]]]:
        """匹配 + 返回 regex capture 结果.

        Returns:
            list of (spec_id, groups, full_match, spans).
            - groups: regex 捕获组列表 (不含整体匹配).
            - full_match: 整体匹配文本 (group 0).
            - spans: 各 group 的位置, spans[0] 为整体匹配, spans[i] 对应 groups[i-1].
        """
        ...

    def clear(self) -> None:
        """清空全部 spec 与 rule."""
        ...

    def spec_count(self) -> int:
        """已注册 spec 数."""
        ...

    def rule_count(self) -> int:
        """当前 engine 规则数."""
        ...

    def has_spec(self, spec_id: int) -> bool:
        """spec_id 是否已注册."""
        ...


@runtime_checkable
class FanOutOrchestratorProtocol(Protocol):
    """Intent fan-out 编排引擎抽象.

    Python 实现用于测试; 生产走 corecore.IntentOrchestrator (Rust).
    """

    def plan(self, intents: list[dict]) -> FanOutPlan:
        """对 Intent 列表做分组编排, 返回 FanOutPlan.

        Args:
            intents: list of Intent-as-dict, 含 kind/target/... 字段.

        Returns:
            FanOutPlan: 分组结果.
        """
        ...

    def check_breaker(self, target: str) -> tuple[bool, str]:
        """查询熔断器状态.

        Returns:
            (is_closed: bool, state: str) — state 为 "closed"|"half_open"|"open".
        """
        ...

    def record_success(self, target: str) -> None:
        """记录一次成功调用, 更新熔断器."""
        ...

    def record_failure(self, target: str) -> None:
        """记录一次失败调用, 更新熔断器."""
        ...

    def reset_all(self) -> None:
        """重置所有熔断器状态."""
        ...


@runtime_checkable
class TraceSerializerProtocol(Protocol):
    """Trace record 序列化抽象.

    Python 实现用于测试; 生产走 corecore.trace_serde 函数 (Rust).
    """

    def encode_intents(self, intents: list[dict]) -> bytes:
        """将 Intent 列表编码为 JSON bytes."""
        ...

    def encode_send_result(
        self,
        succeeded: int,
        failed: int,
        errors: dict[str, str],
        deliveries: list[dict],
    ) -> bytes:
        """将发送结果编码为 JSON bytes."""
        ...


class FanOutPlan:
    """FanOutOrchestrator.plan() 返回值.

    Attributes:
        grouped: list of (intent_kind, target, intent_indices).
        skipped: list of 被跳过的 intent 索引 (无 target).
    """

    __slots__ = ("grouped", "skipped")

    def __init__(
        self,
        grouped: list[tuple[str, str, list[int]]],
        skipped: list[int],
    ) -> None:
        self.grouped = grouped
        self.skipped = skipped

    def __repr__(self) -> str:
        return f"FanOutPlan(grouped={len(self.grouped)}, skipped={len(self.skipped)})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FanOutPlan):
            return NotImplemented
        return self.grouped == other.grouped and self.skipped == other.skipped
