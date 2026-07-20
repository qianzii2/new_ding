# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Assertion helpers shared by ``tests/unit/core`` test modules.

These helpers replace bare ``assert`` statements so tests satisfy Ruff's
``S101`` rule while still providing richer failure diagnostics than the
built-in ``assert`` keyword.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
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
    """Check that ``actual == expected``.

    Args:
        actual: Value produced by the unit under test.
        expected: Reference value the test asserts.
        label: Optional human-readable label for the assertion.
    """
    if actual != expected:
        prefix = label or "values differ"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_not_equal(actual: object, unexpected: object, label: str = "") -> None:
    """Check that ``actual != unexpected``.

    Args:
        actual: Value produced by the unit under test.
        unexpected: Value the result must not equal.
        label: Optional human-readable label for the assertion.
    """
    if actual == unexpected:
        prefix = label or "values unexpectedly equal"
        _fail(f"{prefix}: actual={actual!r}")


def expect_true(condition: object, label: str) -> None:
    """Check that ``condition`` is truthy.

    Args:
        condition: Predicate that must hold for the test to pass.
        label: Diagnostic surfaced when ``condition`` is falsy.
    """
    if not condition:
        _fail(label)


def expect_false(condition: object, label: str) -> None:
    """Check that ``condition`` is falsy.

    Args:
        condition: Predicate that must be falsy.
        label: Diagnostic surfaced when ``condition`` is truthy.
    """
    if condition:
        _fail(label)


def expect_is(actual: object, expected: object, label: str = "") -> None:
    """Check identity equality (``actual is expected``).

    Args:
        actual: Value produced by the unit under test.
        expected: Reference object the result must point to.
        label: Optional human-readable label for the assertion.
    """
    if actual is not expected:
        prefix = label or "identity mismatch"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_is_not(actual: object, other: object, label: str = "") -> None:
    """Check that ``actual is not other``.

    Args:
        actual: Value produced by the unit under test.
        other: Object the result must not be identical to.
        label: Optional human-readable label for the assertion.
    """
    if actual is other:
        prefix = label or "identity unexpectedly equal"
        _fail(f"{prefix}: actual={actual!r}")


def expect_none(value: object, label: str = "") -> None:
    """Check that ``value`` is ``None``.

    Args:
        value: Value to test.
        label: Optional human-readable label for the assertion.
    """
    if value is not None:
        prefix = label or "expected None"
        _fail(f"{prefix}: actual={value!r}")


def expect_not_none(value: object, label: str = "") -> None:
    """Check that ``value`` is not ``None``.

    Args:
        value: Value to test.
        label: Optional human-readable label for the assertion.
    """
    if value is None:
        prefix = label or "expected non-None value"
        _fail(prefix)


def expect_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """Check that ``needle`` is a member of ``haystack``.

    Args:
        needle: Element the test expects to find.
        haystack: Iterable that should contain ``needle``.
        label: Optional human-readable label for the assertion.
    """
    if needle not in haystack:
        prefix = label or "value not in haystack"
        _fail(f"{prefix}: needle={needle!r}")


def expect_not_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """Check that ``needle`` is **not** a member of ``haystack``.

    Args:
        needle: Element the test expects to be absent.
        haystack: Iterable that should not contain ``needle``.
        label: Optional human-readable label for the assertion.
    """
    if needle in haystack:
        prefix = label or "value unexpectedly in haystack"
        _fail(f"{prefix}: needle={needle!r}")


def expect_len(container: object, expected: int, label: str = "") -> None:
    """Check that ``len(container) == expected``.

    Args:
        container: Sized object to measure.
        expected: Expected size.
        label: Optional human-readable label for the assertion.
    """
    expect_equal(len(container), expected, label or "length mismatch")  # type: ignore[arg-type]


def expect_gt(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual > threshold``.

    Args:
        actual: Numeric value to test.
        threshold: Lower bound (exclusive).
        label: Diagnostic surfaced when the predicate fails.
    """
    if not actual > threshold:
        _fail(label)


def expect_lt(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual < threshold``.

    Args:
        actual: Numeric value to test.
        threshold: Upper bound (exclusive).
        label: Diagnostic surfaced when the predicate fails.
    """
    if not actual < threshold:
        _fail(label)


def expect_ge(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual >= threshold``.

    Args:
        actual: Numeric value to test.
        threshold: Lower bound (inclusive).
        label: Diagnostic surfaced when the predicate fails.
    """
    if not actual >= threshold:
        _fail(label)


def expect_le(actual: float, threshold: float, label: str) -> None:
    """Check that ``actual <= threshold``.

    Args:
        actual: Numeric value to test.
        threshold: Upper bound (inclusive).
        label: Diagnostic surfaced when the predicate fails.
    """
    if not actual <= threshold:
        _fail(label)


def expect_contains(haystack: str, needle: str, label: str = "") -> None:
    """Check that ``needle`` is a substring of ``haystack``.

    Args:
        haystack: String to inspect.
        needle: Substring that must appear in ``haystack``.
        label: Optional human-readable label for the assertion.
    """
    if needle not in haystack:
        prefix = label or "substring missing"
        _fail(f"{prefix}: needle={needle!r}")


def expect_raises(
    exc_type: type[BaseException],
    func: AbstractContextManager[Any] | Any,
    *args: Any,
    label: str = "",
) -> None:
    """Check that invoking ``func(*args)`` raises ``exc_type``.

    Args:
        exc_type: Exception class that must be raised.
        func: Callable or context manager to exercise.
        *args: Positional arguments forwarded to ``func``.
        label: Optional human-readable label for the assertion.
    """
    label_prefix = label or "wrong exception raised"
    try:
        result = func(*args)
    except exc_type:
        return
    if isinstance(result, BaseException):
        _fail(f"{label_prefix}: got {type(result).__name__}")
    _fail(label_prefix)


def expect_subset(superset: Mapping[Any, object], subset: Mapping[Any, object]) -> None:
    """Check that ``subset`` is a subset of ``superset`` (key/value match).

    Args:
        superset: Mapping that should contain all ``subset`` items.
        subset: Items that must be present in ``superset`` with equal values.
    """
    for key, expected in subset.items():
        if key not in superset:
            _fail(f"missing key {key!r}")
        expect_equal(superset[key], expected, f"value for key {key!r}")


def expect_isinstance(value: object, types: type | tuple[type, ...], label: str = "") -> None:
    """Check that ``value`` is an instance of ``types``.

    Args:
        value: Object to type-check.
        types: Type or tuple of acceptable types.
        label: Optional human-readable label for the assertion.
    """
    if not isinstance(value, types):
        prefix = label or "type mismatch"
        _fail(f"{prefix}: actual type={type(value).__name__}")


def expect_approx(actual: float, expected: float, abs_tol: float = 1e-9, label: str = "") -> None:
    """Check that ``actual`` is within ``abs_tol`` of ``expected``.

    Args:
        actual: Numeric value to test.
        expected: Reference value.
        abs_tol: Absolute tolerance for the comparison.
        label: Optional human-readable label for the assertion.
    """
    if abs(actual - expected) > abs_tol:
        prefix = label or "values not approximately equal"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r} abs_tol={abs_tol}")


def expect_all_in(items: Iterable[object], container: Iterable[object], label: str = "") -> None:
    """Check that every element of ``items`` is a member of ``container``.

    Args:
        items: Elements that must all appear in ``container``.
        container: Iterable that should hold every element.
        label: Optional human-readable label for the assertion.
    """
    members = list(container)
    for item in items:
        if item not in members:
            prefix = label or "missing element"
            _fail(f"{prefix}: item={item!r}")


def expect_seq_equal(
    actual: Sequence[object],
    expected: Sequence[object],
    label: str = "",
) -> None:
    """Check that two sequences have equal length and equal elements.

    Args:
        actual: Sequence produced by the unit under test.
        expected: Reference sequence.
        label: Optional human-readable label for the assertion.
    """
    expect_equal(list(actual), list(expected), label or "sequence mismatch")
