# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Rule 抽象 + 全部规则实现.

Rule.matches(env) 命中返回 re.Match (捕获组可用), 失败返回 None.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, override

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .envelope import Envelope, MsgKind, SourceKind

# 命中但无捕获组时返回的占位 Match (空正则匹配空串, re.Match 不可变, 可安全共享).
# 生产匹配走 corecore Rust 引擎 (返回 _MatchProxy), 此占位仅服务 Rule 协议与测试.
# 设计原因: Rule.matches() 返回 re.Match | None, 其中 None 表示"未命中", 而
# 命中但无捕获组时需要区分两个语义, 所以用此占位对象而非 None. 生产路径中
# _collect_intents_rust 对无捕获组的 spec 不写入 match (保留 env.match 原值),
# 与此处 Python Rule 路径的 _EMPTY_MATCH 语义不同但互不干扰.
_EMPTY_MATCH: re.Match[str] = re.match(r".*", "")


class Rule(ABC):
    """规则基类."""

    @abstractmethod
    def matches(self, env: Envelope) -> re.Match[str] | None:
        r"""判断 envelope 是否命中规则.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 命中返回 re.Match (无捕获用 ``_EMPTY_MATCH``
            占位), 失败返回 None.
        """


class SourceRule(Rule):
    """按 source.kind / source.name 过滤.

    两者都可选, 都未设时永远命中.

    Args:
        kind: 可选, 仅匹配此 source.kind.
        names: 可选, 仅匹配 source.name 在该集合内.
    """

    def __init__(
        self,
        *,
        kind: SourceKind | None = None,
        names: Sequence[str] | None = None,
    ) -> None:
        self._kind = kind
        self._names = frozenset(names) if names is not None else None

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """匹配 source 信息.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 命中返回占位 Match 对象, 不命中返回 None.
        """
        if env.source is None:
            return None
        if self._kind is not None and env.source.kind != self._kind:
            return None
        if self._names is not None and env.source.name not in self._names:
            return None
        return _EMPTY_MATCH  # 命中无捕获


class MsgKindRule(Rule):
    """按消息类型过滤.

    Args:
        *kinds: 至少一个 MsgKind.

    Raises:
        ValueError: 没传任何 MsgKind.
    """

    def __init__(self, *kinds: MsgKind) -> None:
        if not kinds:
            msg = "MsgKindRule 至少需要一个 MsgKind"
            raise ValueError(msg)
        self._kinds = frozenset(kinds)

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """匹配 env.msg_kind.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 命中返回占位 Match 对象, 不命中返回 None.
        """
        if env.msg_kind in self._kinds:
            return _EMPTY_MATCH
        return None


class TypeRule(Rule):
    """按 envelope.type 字符串 pattern 匹配.

    支持 `*` / `erp.*` / `order.**`.

    Args:
        pattern: 类型 pattern. ``*`` 永远命中; ``erp.*`` 匹配单段;
            ``erp.**`` 匹配多段.
    """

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

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """匹配 env.type.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 命中返回 Match 对象, 不命中返回 None.
        """
        if self._matcher is None:
            return _EMPTY_MATCH
        return self._matcher.match(env.type or "")


class RegexRule(Rule):
    """按 env.text 匹配正则, 捕获组可用.

    Args:
        pattern: 正则 pattern.
        flags: re flags.
    """

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self._compiled = re.compile(pattern, flags)

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """匹配 env.text.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 命中返回 Match 对象 (含捕获组), 不命中返回 None.
        """
        return self._compiled.search(env.text or "")


class KeywordRule(Rule):
    """包含任一关键词即命中.

    Args:
        *kws: 关键词列表.
        case_sensitive: 是否大小写敏感.

    Raises:
        ValueError: 没传任何非空关键词.
    """

    def __init__(self, *kws: str, case_sensitive: bool = False) -> None:
        cleaned = tuple(k.strip() for k in kws if k and k.strip())
        if not cleaned:
            msg = "KeywordRule 至少需要一个非空关键词"
            raise ValueError(msg)
        self._case = case_sensitive
        self._kws = cleaned if case_sensitive else tuple(k.lower() for k in cleaned)

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """匹配 env.text.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 命中返回占位 Match 对象, 不命中返回 None.
        """
        text = env.text or ""
        if not self._case:
            text = text.lower()
        for kw in self._kws:
            if kw in text:
                return _EMPTY_MATCH
        return None


class AllRule(Rule):
    """AND 组合.

    Args:
        *rules: 子规则 (至少一条).

    Raises:
        ValueError: 没传任何子规则.
    """

    def __init__(self, *rules: Rule) -> None:
        if not rules:
            msg = "AllRule 至少需要一条子规则"
            raise ValueError(msg)
        self._rules = rules

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """所有子规则都命中才命中, 返回首个 match.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 全部子规则命中时返回首个 match,
            任意一个不命中返回 None.
        """
        first_match: re.Match[str] | None = None
        for r in self._rules:
            m = r.matches(env)
            if m is None:
                return None
            if first_match is None:
                first_match = m
        return first_match


class AnyRule(Rule):
    """OR 组合.

    Args:
        *rules: 子规则 (至少一条).

    Raises:
        ValueError: 没传任何子规则.
    """

    def __init__(self, *rules: Rule) -> None:
        if not rules:
            msg = "AnyRule 至少需要一条子规则"
            raise ValueError(msg)
        self._rules = rules

    @override
    def matches(self, env: Envelope) -> re.Match[str] | None:
        """任一子规则命中即命中, 返回该 match.

        Args:
            env: 待判断的 envelope.

        Returns:
            re.Match[str] | None: 任一子规则命中时返回其 match,
            全部不命中返回 None.
        """
        for r in self._rules:
            m = r.matches(env)
            if m is not None:
                return m
        return None


__all__ = [
    "AllRule",
    "AnyRule",
    "KeywordRule",
    "MsgKindRule",
    "RegexRule",
    "Rule",
    "SourceRule",
    "TypeRule",
]
