# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""tests/unit/features 显式断言辅助函数。

集中提供兼容 S101 风格的断言函数，避免测试用例重复书写
``if not X: raise`` 这种样板代码。每个 ``expect_*`` 在断言不成立时
抛出 ``AssertionError``。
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
    """为 ``expect_equal`` 与 ``expect_not_equal`` 构造失败信息。

    返回值:
        适合传入 ``AssertionError`` 的格式化字符串。
    """
    detail = f" | {message}" if message else ""
    return f"expect_equal failed | expected={expected!r}, actual={actual!r}{detail}"


def expect_equal(actual: Any, expected: Any, message: str = "") -> None:
    """断言 ``actual == expected``。

    参数:
        actual: 待测的实际值。
        expected: 期望值。
        message: 追加到失败信息末尾的可选诊断提示。

    抛出:
        AssertionError: 当 ``actual != expected`` 时。
    """
    if actual != expected:
        text = _equal_message(actual, expected, message)
        raise AssertionError(text)


def expect_not_equal(actual: Any, expected: Any, message: str = "") -> None:
    """断言 ``actual != expected``。

    参数:
        actual: 待测的实际值。
        expected: 不允许匹配的值。
        message: 追加到失败信息末尾的可选诊断提示。

    抛出:
        AssertionError: 当 ``actual == expected`` 时。
    """
    if actual == expected:
        detail = f" | {message}" if message else ""
        text = f"expect_not_equal failed | both sides equal {expected!r}{detail}"
        raise AssertionError(text)


def expect_true(value: Any, message: str = "") -> None:
    """断言给定值为真值（truthy）。

    参数:
        value: 待测的值。
        message: 用作失败信息的可选诊断提示，会覆盖默认错误文本。

    抛出:
        AssertionError: 当 ``not value`` 为真时。
    """
    if not value:
        raise AssertionError(message or "expect_true failed | value was falsy")


def expect_false(value: Any, message: str = "") -> None:
    """断言给定值为假值（falsy）。

    参数:
        value: 待测的值。
        message: 用作失败信息的可选诊断提示，会覆盖默认错误文本。

    抛出:
        AssertionError: 当 ``value`` 为真值时。
    """
    if value:
        raise AssertionError(message or "expect_false failed | value was truthy")


def expect_none(value: Any, message: str = "") -> None:
    """断言 ``value is None``。

    参数:
        value: 待测的值。
        message: 用作失败信息的可选诊断提示，会覆盖默认错误文本。

    抛出:
        AssertionError: 当 ``value is not None`` 时。
    """
    if value is not None:
        text = message or f"expect_none failed | got {value!r}"
        raise AssertionError(text)


def expect_not_none(value: Any, message: str = "") -> None:
    """断言 ``value is not None``。

    参数:
        value: 待测的值。
        message: 用作失败信息的可选诊断提示，会覆盖默认错误文本。

    抛出:
        AssertionError: 当 ``value is None`` 时。
    """
    if value is None:
        raise AssertionError(message or "expect_not_none failed | value was None")


def expect_in(needle: Any, haystack: Any, message: str = "") -> None:
    """断言 ``needle in haystack``。

    参数:
        needle: 期望在容器中出现的元素。
        haystack: 被搜索的容器（可迭代对象或字符串）。
        message: 追加到失败信息末尾的可选诊断提示。

    抛出:
        AssertionError: 当 ``needle not in haystack`` 时。
    """
    if needle not in haystack:
        detail = f" | {message}" if message else ""
        text = f"expect_in failed | {needle!r} not in {haystack!r}{detail}"
        raise AssertionError(text)


def expect_not_in(needle: Any, haystack: Any, message: str = "") -> None:
    """断言 ``needle not in haystack``。

    参数:
        needle: 必须不存在的元素。
        haystack: 被搜索的容器（可迭代对象或字符串）。
        message: 追加到失败信息末尾的可选诊断提示。

    抛出:
        AssertionError: 当 ``needle in haystack`` 时。
    """
    if needle in haystack:
        detail = f" | {message}" if message else ""
        text = f"expect_not_in failed | {needle!r} found in {haystack!r}{detail}"
        raise AssertionError(text)


def expect_hasattr(obj: Any, attr: str) -> None:
    """断言 ``hasattr(obj, attr)``。

    参数:
        obj: 待测对象。
        attr: 期望存在的属性名。

    抛出:
        AssertionError: 当 ``not hasattr(obj, attr)`` 时。
    """
    if not hasattr(obj, attr):
        text = f"expect_hasattr failed | {obj!r} missing attribute {attr!r}"
        raise AssertionError(text)


def expect_len_at_least(value: _Iterable[Any] | str, minimum: int) -> None:
    """断言 ``len(value) >= minimum``。

    参数:
        value: 支持 ``len()`` 的对象（容器或字符串）。
        minimum: 长度的下限。

    抛出:
        AssertionError: 当 ``len(value) < minimum`` 时。
    """
    actual_len = len(value)
    if actual_len < minimum:
        text = f"expect_len_at_least failed | need >= {minimum}, got {actual_len}"
        raise AssertionError(text)


def expect_truthy_text(text: str, fragment: str) -> None:
    """断言 ``fragment in text``，并在失败信息中附带上原文。

    参数:
        text: 待测的字符串。
        fragment: 期望在 ``text`` 中出现的子串。

    抛出:
        AssertionError: 当 ``fragment not in text`` 时。
    """
    if fragment not in text:
        message = f"expect_truthy_text failed | missing {fragment!r} in {text!r}"
        raise AssertionError(message)
