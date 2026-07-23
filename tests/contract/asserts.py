# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Contract tests 共用的断言辅助函数.

与 ``tests.unit.core.asserts`` 的差异:
- 本文件是 contract 目录的私有 API,不依赖 unit/core 子目录
- 故意保持薄,不引入"helper module 链"——直接定义,简单可读
- 后续若 contract 规模长到需要 ``asserts.py`` + ``_asserts.py`` 拆分时再拆

为何不直接复用 ``tests.unit.core.asserts``:
- contract 应该是独立、可删的目录,不耦合 unit/
- 单元测试改 helpers 时不应触发 contract 测试的连锁重跑
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

__all__ = [
    "expect_all_in",
    "expect_approx",
    "expect_contains",
    "expect_equal",
    "expect_false",
    "expect_ge",
    "expect_gt",
    "expect_in",
    "expect_is",
    "expect_is_not",
    "expect_isinstance",
    "expect_le",
    "expect_len",
    "expect_lt",
    "expect_none",
    "expect_not_equal",
    "expect_not_in",
    "expect_not_none",
    "expect_raises",
    "expect_seq_equal",
    "expect_subset",
    "expect_true",
]


def _fail(label: str) -> None:
    """抛出 AssertionError,统一 label 文本格式.

    Args:
        label: 失败时附加的诊断文本。
    """
    msg = label or "断言失败"
    raise AssertionError(msg)


def expect_equal(actual: Any, expected: Any, label: str = "") -> None:
    """断言 actual == expected.

    Args:
        actual: 实际值。
        expected: 期望值。
        label: 失败时附加的诊断文本。
    """
    if actual != expected:
        _fail(f"{label} (expected {expected!r}, got {actual!r})")


def expect_not_equal(actual: Any, expected: Any, label: str = "") -> None:
    """断言 actual != expected."""
    if actual == expected:
        _fail(f"{label} ({actual!r} 应不等于 {expected!r})")


def expect_true(value: bool, label: str = "") -> None:
    """断言 value is True."""
    if value is not True:
        _fail(label or f"期望 True,实际 {value!r}")


def expect_false(value: bool, label: str = "") -> None:
    """断言 value is False."""
    if value is not False:
        _fail(label or f"期望 False,实际 {value!r}")


def expect_none(value: Any, label: str = "") -> None:
    """断言 value is None."""
    if value is not None:
        _fail(label or f"期望 None,实际 {value!r}")


def expect_not_none(value: Any, label: str = "") -> None:
    """断言 value is not None."""
    if value is None:
        _fail(label or "期望非 None")


def expect_in(needle: Any, haystack: Iterable[Any], label: str = "") -> None:
    """断言 needle in haystack."""
    if needle not in haystack:
        _fail(label or f"期望 {needle!r} in {list(haystack)!r}")


def expect_not_in(needle: Any, haystack: Iterable[Any], label: str = "") -> None:
    """断言 needle not in haystack."""
    if needle in haystack:
        _fail(label or f"期望 {needle!r} not in {list(haystack)!r}")


def expect_all_in(needles: Iterable[Any], haystack: Iterable[Any], label: str = "") -> None:
    """断言 needles 中每个元素都在 haystack 中."""
    haystack_list = list(haystack)
    for n in needles:
        if n not in haystack_list:
            _fail(label or f"期望 {n!r} in {haystack_list!r}")


def expect_contains(haystack: Any, needle: Any, label: str = "") -> None:
    """断言 needle in haystack(语义同 expect_in,但参数顺序相反以契合自然语言)."""
    if needle not in haystack:
        _fail(label or f"期望 {haystack!r} 包含 {needle!r}")


def expect_is(actual: Any, expected: Any, label: str = "") -> None:
    """断言 actual is expected(对象同一性)."""
    if actual is not expected:
        _fail(label or f"期望 {actual!r} is {expected!r}")


def expect_is_not(actual: Any, expected: Any, label: str = "") -> None:
    """断言 actual is not expected."""
    if actual is expected:
        _fail(label or f"期望 {actual!r} is not {expected!r}")


def expect_isinstance(obj: Any, cls: type | tuple[type, ...], label: str = "") -> None:
    """断言 isinstance(obj, cls)."""
    if not isinstance(obj, cls):
        _fail(label or f"期望 {obj!r} 是 {cls} 实例,实际 {type(obj)!r}")


def expect_gt(actual: Any, threshold: Any, label: str = "") -> None:
    """断言 actual > threshold."""
    if not (actual > threshold):
        _fail(label or f"期望 {actual!r} > {threshold!r}")


def expect_ge(actual: Any, threshold: Any, label: str = "") -> None:
    """断言 actual >= threshold."""
    if not (actual >= threshold):
        _fail(label or f"期望 {actual!r} >= {threshold!r}")


def expect_lt(actual: Any, threshold: Any, label: str = "") -> None:
    """断言 actual < threshold."""
    if not (actual < threshold):
        _fail(label or f"期望 {actual!r} < {threshold!r}")


def expect_le(actual: Any, threshold: Any, label: str = "") -> None:
    """断言 actual <= threshold."""
    if not (actual <= threshold):
        _fail(label or f"期望 {actual!r} <= {threshold!r}")


def expect_approx(actual: float, expected: float, rel: float = 1e-9, label: str = "") -> None:
    """断言 |actual - expected| <= rel * max(|expected|, 1)."""
    tol = rel * max(abs(expected), 1.0)
    if abs(actual - expected) > tol:
        _fail(label or f"期望 {actual!r} ≈ {expected!r} (rel={rel})")


def expect_len(value: Any, expected: int, label: str = "") -> None:
    """断言 len(value) == expected."""
    actual_len = len(value)
    if actual_len != expected:
        _fail(label or f"期望 len == {expected},实际 {actual_len}")


def expect_raises(exc_type: type[BaseException], label: str = "") -> Any:
    """上下文管理器:断言 with 块内抛出 exc_type.

    Returns:
        上下文管理器,使用时 ``with expect_raises(SomeError): ...``。
    """

    class _Ctx:
        def __enter__(self_inner) -> _Ctx:  # ruff:ignore[invalid-first-argument-name-for-method]
            return self_inner

        def __exit__(self_inner, exc_type_seen, exc, tb) -> bool:  # ruff:ignore[invalid-first-argument-name-for-method]
            if exc_type_seen is None:
                _fail(label or f"期望抛出 {exc_type.__name__},实际未抛")
            if not issubclass(exc_type_seen, exc_type):
                _fail(label or f"期望抛出 {exc_type.__name__},实际 {exc_type_seen.__name__}: {exc}")
            return True

    return _Ctx()


def expect_seq_equal(actual: Iterable[Any], expected: Iterable[Any], label: str = "") -> None:
    """断言两个序列逐项相等."""
    a, b = list(actual), list(expected)
    if a != b:
        _fail(label or f"序列不相等: expected={b!r}, actual={a!r}")


def expect_subset(subset: Iterable[Any], full: Iterable[Any], label: str = "") -> None:
    """断言 set(subset) <= set(full)."""
    s, f = set(subset), set(full)
    if not s.issubset(f):
        missing = s - f
        _fail(label or f"期望 {subset!r} ⊆ {full!r},缺失 {missing!r}")
