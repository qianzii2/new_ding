# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""tests/unit/features explicit assertion helpers.

Centralized S101-compatible assertion functions, so test cases avoid the
``if not X: raise`` boilerplate. Each ``expect_*`` raises ``AssertionError``
when the predicate is not satisfied.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable as _Iterable
    from collections.abc import Mapping as _Mapping
else:
    _Iterable = Iterable
    _Mapping = Mapping


def _equal_message(actual: Any, expected: Any, message: str) -> str:
    """Build the failure message for ``expect_equal`` and ``expect_not_equal``.

    Returns:
        A formatted string suitable for ``AssertionError``.
    """
    detail = f" | {message}" if message else ""
    return f"expect_equal failed | expected={expected!r}, actual={actual!r}{detail}"


def expect_equal(actual: Any, expected: Any, message: str = "") -> None:
    """Assert ``actual == expected``.

    Args:
        actual: Value under test.
        expected: Expected value.
        message: Optional diagnostic hint appended to the failure message.

    Raises:
        AssertionError: When ``actual != expected``.
    """
    if actual != expected:
        text = _equal_message(actual, expected, message)
        raise AssertionError(text)


def expect_not_equal(actual: Any, expected: Any, message: str = "") -> None:
    """Assert ``actual != expected``.

    Args:
        actual: Value under test.
        expected: Value that must not match.
        message: Optional diagnostic hint appended to the failure message.

    Raises:
        AssertionError: When ``actual == expected``.
    """
    if actual == expected:
        detail = f" | {message}" if message else ""
        text = f"expect_not_equal failed | both sides equal {expected!r}{detail}"
        raise AssertionError(text)


def expect_true(value: Any, message: str = "") -> None:
    """Assert the given value is truthy.

    Args:
        value: Value under test.
        message: Optional diagnostic hint replacing the default error.

    Raises:
        AssertionError: When ``not value`` is true.
    """
    if not value:
        raise AssertionError(message or "expect_true failed | value was falsy")


def expect_false(value: Any, message: str = "") -> None:
    """Assert the given value is falsy.

    Args:
        value: Value under test.
        message: Optional diagnostic hint replacing the default error.

    Raises:
        AssertionError: When ``value`` is truthy.
    """
    if value:
        raise AssertionError(message or "expect_false failed | value was truthy")


def expect_none(value: Any, message: str = "") -> None:
    """Assert ``value is None``.

    Args:
        value: Value under test.
        message: Optional diagnostic hint replacing the default error.

    Raises:
        AssertionError: When ``value is not None``.
    """
    if value is not None:
        text = message or f"expect_none failed | got {value!r}"
        raise AssertionError(text)


def expect_not_none(value: Any, message: str = "") -> None:
    """Assert ``value is not None``.

    Args:
        value: Value under test.
        message: Optional diagnostic hint replacing the default error.

    Raises:
        AssertionError: When ``value is None``.
    """
    if value is None:
        raise AssertionError(message or "expect_not_none failed | value was None")


def expect_in(needle: Any, haystack: Any, message: str = "") -> None:
    """Assert ``needle in haystack``.

    Args:
        needle: Element expected to be found.
        haystack: Container (iterable or string).
        message: Optional diagnostic hint appended to the failure message.

    Raises:
        AssertionError: When ``needle not in haystack``.
    """
    if needle not in haystack:
        detail = f" | {message}" if message else ""
        text = f"expect_in failed | {needle!r} not in {haystack!r}{detail}"
        raise AssertionError(text)


def expect_not_in(needle: Any, haystack: Any, message: str = "") -> None:
    """Assert ``needle not in haystack``.

    Args:
        needle: Element that must be absent.
        haystack: Container (iterable or string).
        message: Optional diagnostic hint appended to the failure message.

    Raises:
        AssertionError: When ``needle in haystack``.
    """
    if needle in haystack:
        detail = f" | {message}" if message else ""
        text = f"expect_not_in failed | {needle!r} found in {haystack!r}{detail}"
        raise AssertionError(text)


def expect_hasattr(obj: Any, attr: str) -> None:
    """Assert ``hasattr(obj, attr)``.

    Args:
        obj: Object under test.
        attr: Attribute name expected to exist.

    Raises:
        AssertionError: When ``not hasattr(obj, attr)``.
    """
    if not hasattr(obj, attr):
        text = f"expect_hasattr failed | {obj!r} missing attribute {attr!r}"
        raise AssertionError(text)


def expect_len_at_least(value: _Iterable[Any] | str, minimum: int) -> None:
    """Assert ``len(value) >= minimum``.

    Args:
        value: Sized object (container or string).
        minimum: Lower bound on length.

    Raises:
        AssertionError: When ``len(value) < minimum``.
    """
    actual_len = len(value)
    if actual_len < minimum:
        text = f"expect_len_at_least failed | need >= {minimum}, got {actual_len}"
        raise AssertionError(text)


def expect_truthy_text(text: str, fragment: str) -> None:
    """Assert ``fragment in text`` and append ``text`` to the failure message.

    Args:
        text: String under test.
        fragment: Substring expected to occur in ``text``.

    Raises:
        AssertionError: When ``fragment not in text``.
    """
    if fragment not in text:
        message = f"expect_truthy_text failed | missing {fragment!r} in {text!r}"
        raise AssertionError(message)
