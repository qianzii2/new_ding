# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Assertion helpers for unit/app tests.

These helpers replace bare ``assert`` statements so tests satisfy Ruff's
``S101`` rule while still providing richer failure diagnostics than the
built-in ``assert`` keyword.
"""

from __future__ import annotations

import re as _re
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable
    from contextlib import AbstractContextManager


def _fail(message: str) -> NoReturn:
    """Format and raise the assertion failure.

    Args:
        message: Diagnostic surfaced to the test runner.

    Raises:
        AssertionError: Always raised with ``message``.
    """
    raise AssertionError(message)


def expect_equal(actual: object, expected: object, label: str = "") -> None:
    """Check that ``actual == expected``."""
    if actual != expected:
        prefix = label or "values differ"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_not_equal(actual: object, unexpected: object, label: str = "") -> None:
    """Check that ``actual != unexpected``."""
    if actual == unexpected:
        prefix = label or "values unexpectedly equal"
        _fail(f"{prefix}: actual={actual!r}")


def expect_true(condition: object, label: str) -> None:
    """Check that ``condition`` is truthy."""
    if not condition:
        _fail(label)


def expect_false(condition: object, label: str) -> None:
    """Check that ``condition`` is falsy."""
    if condition:
        _fail(label)


def expect_is(actual: object, expected: object, label: str = "") -> None:
    """Check identity equality."""
    if actual is not expected:
        prefix = label or "identity mismatch"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_is_not(actual: object, other: object, label: str = "") -> None:
    """Check that ``actual is not other``."""
    if actual is other:
        prefix = label or "identity unexpectedly equal"
        _fail(f"{prefix}: actual={actual!r}")


def expect_is_none(value: object, label: str = "") -> None:
    """Check that ``value`` is ``None``."""
    if value is not None:
        prefix = label or "expected None"
        _fail(f"{prefix}: actual={value!r}")


def expect_is_not_none(value: object, label: str = "") -> None:
    """Check that ``value`` is not ``None``."""
    if value is None:
        prefix = label or "expected non-None value"
        _fail(prefix)


def expect_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """Check that ``needle`` is a member of ``haystack``."""
    if needle not in haystack:
        prefix = label or "value not in haystack"
        _fail(f"{prefix}: needle={needle!r}")


def expect_not_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """Check that ``needle`` is not a member of ``haystack``."""
    if needle in haystack:
        prefix = label or "value unexpectedly in haystack"
        _fail(f"{prefix}: needle={needle!r}")


def expect_len(container: object, expected: int, label: str = "") -> None:
    """Check that ``len(container) == expected``."""
    expect_equal(len(container), expected, label or "length mismatch")  # type: ignore[arg-type]


def expect_gt(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual > threshold``."""
    if not actual > threshold:
        _fail(label)


def expect_ge(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual >= threshold``."""
    if not actual >= threshold:
        _fail(label)


def expect_le(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual <= threshold``."""
    if not actual <= threshold:
        _fail(label)


def expect_lt(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual < threshold``."""
    if not actual < threshold:
        _fail(label)


def expect_contains(haystack: str, needle: str, label: str = "") -> None:
    """Check that ``needle`` is a substring of ``haystack``."""
    if needle not in haystack:
        prefix = label or "substring missing"
        _fail(f"{prefix}: needle={needle!r}")


def expect_raises(
    exc_type: type[BaseException],
    func: AbstractContextManager[Any] | Any,
    *args: Any,
    label: str = "",
) -> None:
    """Check that invoking ``func(*args)`` raises ``exc_type``."""
    label_prefix = label or "wrong exception raised"
    try:
        result = func(*args)
    except exc_type:
        return
    if isinstance(result, BaseException):
        _fail(f"{label_prefix}: got {type(result).__name__}")
    _fail(label_prefix)


def expect_isinstance(
    value: object,
    types: type | tuple[type, ...],
    label: str = "",
) -> None:
    """Check that ``value`` is an instance of ``types``."""
    if not isinstance(value, types):
        prefix = label or "type mismatch"
        _fail(f"{prefix}: actual type={type(value).__name__}")


def expect_call_count(
    mock_attr: Any,
    expected: int,
    *,
    label: str = "call_count",
) -> None:
    """Check that ``mock_attr.call_count == expected``.

    Raises:
        TypeError: 当 ``mock_attr`` 没有 ``call_count`` 属性时。
    """
    if not hasattr(mock_attr, "call_count"):
        msg = f"object has no call_count attr: {type(mock_attr).__name__}"
        raise TypeError(msg)
    expect_equal(mock_attr.call_count, expected, label)


def expect_attr(
    obj: object,
    attr: str,
    expected: object,
    label: str = "",
) -> None:
    """Check that ``getattr(obj, attr) == expected``."""
    actual = getattr(obj, attr)
    expect_equal(actual, expected, label or f"attribute {attr!r} mismatch")


def expect_truthy(value: object, label: str) -> None:
    """Check that ``value`` is truthy."""
    if not value:
        _fail(label)


def expect_starts_with(haystack: str, prefix: str, label: str = "") -> None:
    """Check that ``haystack`` starts with ``prefix``."""
    if not haystack.startswith(prefix):
        msg = label or f"expected {haystack!r} to start with {prefix!r}"
        _fail(msg)


def expect_ends_with(haystack: str, suffix: str, label: str = "") -> None:
    """Check that ``haystack`` ends with ``suffix``."""
    if not haystack.endswith(suffix):
        msg = label or f"expected {haystack!r} to end with {suffix!r}"
        _fail(msg)


def expect_regex(text: str, pattern: str, label: str = "") -> None:
    """Check that ``pattern`` regex matches ``text``."""
    if not _re.search(pattern, text):
        msg = label or f"pattern {pattern!r} did not match in text"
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
