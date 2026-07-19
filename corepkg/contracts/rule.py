"""Rule 抽象 + 全部规则实现。

Rule.matches(env) 命中返回 re.Match（捕获组可用），失败返回 None。
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Sequence

from .envelope import Envelope, MsgKind, SourceKind


class Rule(ABC):
    """规则基类。"""

    @abstractmethod
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """命中返回 re.Match,失败返回 None。"""


class SourceRule(Rule):
    """按 source.kind / source.name 过滤。两者都可选,都未设 = 永远命中。"""

    def __init__(
        self,
        *,
        kind: SourceKind | None = None,
        names: Sequence[str] | None = None,
    ) -> None:
        self._kind = kind
        self._names = frozenset(names) if names is not None else None

    def matches(self, env: Envelope) -> re.Match[str] | None:
        if env.source is None:
            return None
        if self._kind is not None and env.source.kind != self._kind:
            return None
        if self._names is not None and env.source.name not in self._names:
            return None
        return re.match(r".*", "")  # 命中无捕获


class MsgKindRule(Rule):
    """按消息类型过滤。"""

    def __init__(self, *kinds: MsgKind) -> None:
        if not kinds:
            raise ValueError("MsgKindRule 至少需要一个 MsgKind")
        self._kinds = frozenset(kinds)

    def matches(self, env: Envelope) -> re.Match[str] | None:
        if env.msg_kind in self._kinds:
            return re.match(r".*", "")
        return None


class TypeRule(Rule):
    """按 envelope.type 字符串 pattern 匹配。支持 `*` / `erp.*` / `order.**`。"""

    def __init__(self, pattern: str) -> None:
        self._pattern = pattern
        if pattern == "*":
            self._matcher: re.Pattern[str] | None = None
        elif pattern.endswith(".**"):
            prefix = pattern[:-3]
            self._matcher = re.compile(rf"^{re.escape(prefix)}.*$")
        elif pattern.endswith(".*"):
            prefix = pattern[:-2]
            self._matcher = re.compile(rf"^{re.escape(prefix)}\.[^.]+$")
        else:
            self._matcher = re.compile(rf"^{re.escape(pattern)}$")

    def matches(self, env: Envelope) -> re.Match[str] | None:
        if self._matcher is None:
            return re.match(r".*", "")
        m = self._matcher.match(env.type or "")
        return m


class RegexRule(Rule):
    """按 env.text 匹配正则,捕获组可用。"""

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self._compiled = re.compile(pattern, flags)

    def matches(self, env: Envelope) -> re.Match[str] | None:
        return self._compiled.search(env.text or "")


class KeywordRule(Rule):
    """包含任一关键词即命中。"""

    def __init__(self, *kws: str, case_sensitive: bool = False) -> None:
        cleaned = tuple(k.strip() for k in kws if k and k.strip())
        if not cleaned:
            raise ValueError("KeywordRule 至少需要一个非空关键词")
        self._case = case_sensitive
        self._kws = kws if case_sensitive else tuple(k.lower() for k in kws)

    def matches(self, env: Envelope) -> re.Match[str] | None:
        text = env.text or ""
        if not self._case:
            text = text.lower()
        for kw in self._kws:
            if kw in text:
                return re.match(r".*", "")
        return None


class AllRule(Rule):
    """AND 组合。"""

    def __init__(self, *rules: Rule) -> None:
        if not rules:
            raise ValueError("AllRule 至少需要一条子规则")
        self._rules = rules

    def matches(self, env: Envelope) -> re.Match[str] | None:
        first_match: re.Match[str] | None = None
        for r in self._rules:
            m = r.matches(env)
            if m is None:
                return None
            if first_match is None:
                first_match = m
        return first_match


class AnyRule(Rule):
    """OR 组合。"""

    def __init__(self, *rules: Rule) -> None:
        if not rules:
            raise ValueError("AnyRule 至少需要一条子规则")
        self._rules = rules

    def matches(self, env: Envelope) -> re.Match[str] | None:
        for r in self._rules:
            m = r.matches(env)
            if m is not None:
                return m
        return None


__all__ = [
    "Rule",
    "SourceRule",
    "MsgKindRule",
    "TypeRule",
    "RegexRule",
    "KeywordRule",
    "AllRule",
    "AnyRule",
]
