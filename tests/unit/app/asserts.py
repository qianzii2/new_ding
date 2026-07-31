# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``unit/app`` 测试的断言辅助函数。

这些辅助函数取代裸露的 ``assert`` 语句，让测试既能满足 Ruff 的
``S101`` 规则，又能提供比内置 ``assert`` 更丰富的失败诊断信息。
"""

from __future__ import annotations

import re as _re
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable
    from contextlib import AbstractContextManager


def _fail(message: str) -> NoReturn:
    """格式化并抛出断言失败。

    参数:
        message: 暴露给测试运行器的诊断信息。

    抛出:
        AssertionError: 始终以 ``message`` 作为内容抛出。
    """
    raise AssertionError(message)


def expect_equal(actual: object, expected: object, label: str = "") -> None:
    """检查 ``actual == expected``。"""
    if actual != expected:
        prefix = label or "值不相等"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_not_equal(actual: object, unexpected: object, label: str = "") -> None:
    """检查 ``actual != unexpected``。"""
    if actual == unexpected:
        prefix = label or "意外地相等"
        _fail(f"{prefix}: actual={actual!r}")


def expect_true(condition: object, label: str = "") -> None:
    """检查 ``condition`` 为真值(truthy)。"""
    if not condition:
        _fail(label or "条件为假")


def expect_false(condition: object, label: str = "") -> None:
    """检查 ``condition`` 为假值(falsy)。"""
    if condition:
        _fail(label or "条件为真")


def expect_is(actual: object, expected: object, label: str = "") -> None:
    """检查身份相等。"""
    if actual is not expected:
        prefix = label or "身份不匹配"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_is_not(actual: object, other: object, label: str = "") -> None:
    """检查 ``actual is not other``。"""
    if actual is other:
        prefix = label or "意外地身份相等"
        _fail(f"{prefix}: actual={actual!r}")


def expect_is_none(value: object, label: str = "") -> None:
    """检查 ``value`` 为 ``None``。"""
    if value is not None:
        prefix = label or "期望为 None"
        _fail(f"{prefix}: actual={value!r}")


def expect_is_not_none(value: object, label: str = "") -> None:
    """检查 ``value`` 不为 ``None``。"""
    if value is None:
        prefix = label or "期望为非 None 的值"
        _fail(prefix)


def expect_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """检查 ``needle`` 是 ``haystack`` 的成员。"""
    if needle not in haystack:
        prefix = label or "值不在容器中"
        _fail(f"{prefix}: needle={needle!r}")


def expect_not_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """检查 ``needle`` 不是 ``haystack`` 的成员。"""
    if needle in haystack:
        prefix = label or "值意外地出现在容器中"
        _fail(f"{prefix}: needle={needle!r}")


def expect_len(container: object, expected: int, label: str = "") -> None:
    """检查 ``len(container) == expected``。"""
    expect_equal(len(container), expected, label or "长度不匹配")  # type: ignore[arg-type]


def expect_gt(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual > threshold``。"""
    if not actual > threshold:
        _fail(label)


def expect_ge(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual >= threshold``。"""
    if not actual >= threshold:
        _fail(label)


def expect_le(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual <= threshold``。"""
    if not actual <= threshold:
        _fail(label)


def expect_lt(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual < threshold``。"""
    if not actual < threshold:
        _fail(label)


def expect_contains(haystack: str, needle: str, label: str = "") -> None:
    """检查 ``needle`` 是 ``haystack`` 的子串。"""
    if needle not in haystack:
        prefix = label or "缺少子串"
        _fail(f"{prefix}: needle={needle!r}")


def expect_raises(
    exc_type: type[BaseException],
    func: AbstractContextManager[Any] | Any,
    *args: Any,
    label: str = "",
) -> None:
    """检查调用 ``func(*args)`` 会抛出 ``exc_type``。"""
    label_prefix = label or "抛出了错误的异常"
    try:
        result = func(*args)
    except exc_type:
        return
    if isinstance(result, BaseException):
        _fail(f"{label_prefix}: 实际抛出 {type(result).__name__}")
    _fail(label_prefix)


def expect_isinstance(
    value: object,
    types: type | tuple[type, ...],
    label: str = "",
) -> None:
    """检查 ``value`` 是 ``types`` 的实例。"""
    if not isinstance(value, types):
        prefix = label or "类型不匹配"
        _fail(f"{prefix}: 实际类型={type(value).__name__}")


def expect_call_count(
    mock_attr: Any,
    expected: int,
    *,
    label: str = "call_count",
) -> None:
    """检查 ``mock_attr.call_count == expected``。

    抛出:
        TypeError: 当 ``mock_attr`` 没有 ``call_count`` 属性时。
    """
    if not hasattr(mock_attr, "call_count"):
        msg = f"对象没有 call_count 属性: {type(mock_attr).__name__}"
        raise TypeError(msg)
    expect_equal(mock_attr.call_count, expected, label)


def expect_attr(
    obj: object,
    attr: str,
    expected: object,
    label: str = "",
) -> None:
    """检查 ``getattr(obj, attr) == expected``。"""
    actual = getattr(obj, attr)
    expect_equal(actual, expected, label or f"属性 {attr!r} 不匹配")


def expect_truthy(value: object, label: str) -> None:
    """检查 ``value`` 为真值(truthy)。"""
    if not value:
        _fail(label)


def expect_starts_with(haystack: str, prefix: str, label: str = "") -> None:
    """检查 ``haystack`` 以 ``prefix`` 开头。"""
    if not haystack.startswith(prefix):
        msg = label or f"期望 {haystack!r} 以 {prefix!r} 开头"
        _fail(msg)


def expect_ends_with(haystack: str, suffix: str, label: str = "") -> None:
    """检查 ``haystack`` 以 ``suffix`` 结尾。"""
    if not haystack.endswith(suffix):
        msg = label or f"期望 {haystack!r} 以 {suffix!r} 结尾"
        _fail(msg)


def expect_regex(text: str, pattern: str, label: str = "") -> None:
    """检查 ``pattern`` 这个正则能匹配到 ``text``。"""
    if not _re.search(pattern, text):
        msg = label or f"正则 {pattern!r} 在文本中没有匹配"
        _fail(msg)


__all__ = [
    "expect_attr",
    "expect_call_count",
    "expect_contains",
    "expect_ends_with",
    "expect_equal",
    "expect_false",
    "expect_ge",
    "expect_gt",
    "expect_in",
    "expect_is",
    "expect_is_none",
    "expect_is_not",
    "expect_is_not_none",
    "expect_isinstance",
    "expect_le",
    "expect_len",
    "expect_lt",
    "expect_not_equal",
    "expect_not_in",
    "expect_raises",
    "expect_regex",
    "expect_starts_with",
    "expect_true",
    "expect_truthy",
]
