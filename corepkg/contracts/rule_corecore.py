# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore 适配层 - rule 模块

当 corecore Rust 扩展可用时，使用 Rust 后端加速；
否则回退到纯 Python 实现。

注意：
- Rust 导出的类名带有 Py 前缀（如 PyRuleEngine），Python 适配层会去掉前缀
- RuleEngine 使用 Rust 版本，但 TypeRule/KeywordRule/RegexRule 保持 Python 实现
  （它们是独立规则类，用于规则组合）

Usage:
    from corepkg.contracts.rule_corecore import RuleEngine, Rule, TypeRule, ...
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import (
        PyRuleEngine as _RustRuleEngine,
        PyMatchResult as _RustMatchResult,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

if TYPE_CHECKING:
    from collections.abc import Sequence
    import re
    from .envelope import Envelope, MsgKind, SourceKind


# Python 回退实现
import re as _re
from abc import ABC, abstractmethod


class Rule(ABC):
    """规则基类."""

    @abstractmethod
    def matches(self, env: Envelope) -> re.Match[str] | None:
        r"""判断 envelope 是否命中规则."""
        ...


class _PythonTypeRule(Rule):
    """Python 回退: TypeRule."""

    def __init__(self, pattern: str) -> None:
        self._pattern = pattern
        if pattern == "*":
            self._matcher: re.Pattern[str] | None = None
        elif pattern.endswith(".**"):
            prefix = pattern[:-3]
            self._matcher = _re.compile(rf"^{_re.escape(prefix)}.*$")
        elif pattern.endswith(".*"):
            prefix = pattern[:-2]
            self._matcher = _re.compile(rf"^{_re.escape(prefix)}\.[^.]+$")
        else:
            self._matcher = _re.compile(rf"^{_re.escape(pattern)}$")

    def matches(self, env: Envelope) -> re.Match[str] | None:
        if self._matcher is None:
            return _re.match(r".*", "")
        return self._matcher.match(env.type or "")


class _PythonKeywordRule(Rule):
    """Python 回退: KeywordRule."""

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
                return _re.match(r".*", "")
        return None


class _PythonRegexRule(Rule):
    """Python 回退: RegexRule."""

    def __init__(self, pattern: str, flags: int = 0) -> None:
        self._compiled = _re.compile(pattern, flags)

    def matches(self, env: Envelope) -> re.Match[str] | None:
        return self._compiled.search(env.text or "")


# 导出符号
__all__ = [
    "RUST_AVAILABLE",
    "Rule",
    "TypeRule",
    "KeywordRule",
    "RegexRule",
    "RuleEngine",
    "MatchResult",
]


def _get_type_rule(pattern: str) -> Rule:
    """创建 TypeRule，优先使用 Rust 后端."""
    return _PythonTypeRule(pattern)


def _get_keyword_rule(*kws: str, case_sensitive: bool = False) -> Rule:
    """创建 KeywordRule，优先使用 Rust 后端."""
    return _PythonKeywordRule(*kws, case_sensitive=case_sensitive)


def _get_regex_rule(pattern: str, flags: int = 0) -> Rule:
    """创建 RegexRule，优先使用 Rust 后端."""
    return _PythonRegexRule(pattern, flags)


# 便捷别名
# 注意：Rust 的 RuleEngine 是整体引擎，包含 add_*_rule 方法。
# Python 回退的 TypeRule/KeywordRule/RegexRule 是独立规则类，用于组合。
# 因此即使 Rust 可用，规则类仍使用 Python 实现。
if _RUST_AVAILABLE:
    # RuleEngine 使用 Rust 版本
    RuleEngine = _RustRuleEngine  # type: ignore
    MatchResult = _RustMatchResult  # type: ignore
    # 规则类（TypeRule/KeywordRule/RegexRule）保持 Python 实现，
    # 因为它们是独立规则对象，而非 RuleEngine 的方法
    TypeRule = _PythonTypeRule
    KeywordRule = _PythonKeywordRule
    RegexRule = _PythonRegexRule
else:
    TypeRule = _PythonTypeRule
    KeywordRule = _PythonKeywordRule
    RegexRule = _PythonRegexRule
    RuleEngine = None  # type: ignore
    MatchResult = None  # type: ignore

RUST_AVAILABLE = _RUST_AVAILABLE
