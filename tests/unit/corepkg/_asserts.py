# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``tests/unit/core`` 测试模块共用的断言辅助函数。

这些辅助函数取代裸露的 ``assert`` 语句，让测试既能满足 Ruff 的
``S101`` 规则，又能提供比内置 ``assert`` 更丰富的失败诊断信息。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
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
    """检查 ``actual == expected``。

    参数:
        actual: 被测单元产生的值。
        expected: 测试断言所使用的参考值。
        label: 可读性更好的人类可读标签。
    """
    if actual != expected:
        prefix = label or "值不相等"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_not_equal(actual: object, unexpected: object, label: str = "") -> None:
    """检查 ``actual != unexpected``。

    参数:
        actual: 被测单元产生的值。
        unexpected: 结果不允许等于的值。
        label: 可读性更好的人类可读标签。
    """
    if actual == unexpected:
        prefix = label or "意外地相等"
        _fail(f"{prefix}: actual={actual!r}")


def expect_true(condition: object, label: str = "") -> None:
    """检查 ``condition`` 为真值（truthy）。

    参数:
        condition: 测试通过所必须成立的谓词。
        label: ``condition`` 为假值时暴露的诊断信息。
    """
    if not condition:
        _fail(label or "条件为假")


def expect_false(condition: object, label: str = "") -> None:
    """检查 ``condition`` 为假值（falsy）。

    参数:
        condition: 必须为假值的谓词。
        label: ``condition`` 为真值时暴露的诊断信息。
    """
    if condition:
        _fail(label or "条件为真")


def expect_is(actual: object, expected: object, label: str = "") -> None:
    """检查身份相等（``actual is expected``）。

    参数:
        actual: 被测单元产生的值。
        expected: 结果必须指向的参考对象。
        label: 可读性更好的人类可读标签。
    """
    if actual is not expected:
        prefix = label or "身份不匹配"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r}")


def expect_is_not(actual: object, other: object, label: str = "") -> None:
    """检查 ``actual is not other``。

    参数:
        actual: 被测单元产生的值。
        other: 结果不允许与之恒等的对象。
        label: 可读性更好的人类可读标签。
    """
    if actual is other:
        prefix = label or "意外地身份相等"
        _fail(f"{prefix}: actual={actual!r}")


def expect_none(value: object, label: str = "") -> None:
    """检查 ``value`` 为 ``None``。

    参数:
        value: 待测的值。
        label: 可读性更好的人类可读标签。
    """
    if value is not None:
        prefix = label or "期望为 None"
        _fail(f"{prefix}: actual={value!r}")


def expect_not_none(value: object, label: str = "") -> None:
    """检查 ``value`` 不为 ``None``。

    参数:
        value: 待测的值。
        label: 可读性更好的人类可读标签。
    """
    if value is None:
        prefix = label or "期望为非 None 的值"
        _fail(prefix)


def expect_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """检查 ``needle`` 是 ``haystack`` 的成员。

    参数:
        needle: 测试期望找到的元素。
        haystack: 应该包含 ``needle`` 的可迭代对象。
        label: 可读性更好的人类可读标签。
    """
    if needle not in haystack:
        prefix = label or "值不在容器中"
        _fail(f"{prefix}: needle={needle!r}")


def expect_not_in(needle: object, haystack: Iterable[object], label: str = "") -> None:
    """检查 ``needle`` **不是** ``haystack`` 的成员。

    参数:
        needle: 测试期望不存在的元素。
        haystack: 不应该包含 ``needle`` 的可迭代对象。
        label: 可读性更好的人类可读标签。
    """
    if needle in haystack:
        prefix = label or "值意外地出现在容器中"
        _fail(f"{prefix}: needle={needle!r}")


def expect_len(container: object, expected: int, label: str = "") -> None:
    """检查 ``len(container) == expected``。

    参数:
        container: 支持 ``len()`` 的对象。
        expected: 期望的长度。
        label: 可读性更好的人类可读标签。
    """
    expect_equal(len(container), expected, label or "长度不匹配")  # type: ignore[arg-type]


def expect_gt(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual > threshold``。

    参数:
        actual: 待测的数值。
        threshold: 下界（不含）。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual > threshold:
        _fail(label)


def expect_lt(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual < threshold``。

    参数:
        actual: 待测的数值。
        threshold: 上界（不含）。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual < threshold:
        _fail(label)


def expect_ge(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual >= threshold``。

    参数:
        actual: 待测的数值。
        threshold: 下界（含）。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual >= threshold:
        _fail(label)


def expect_le(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual <= threshold``。

    参数:
        actual: 待测的数值。
        threshold: 上界（含）。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual <= threshold:
        _fail(label)


def expect_contains(haystack: str, needle: str, label: str = "") -> None:
    """检查 ``needle`` 是 ``haystack`` 的子串。

    参数:
        haystack: 待检查的字符串。
        needle: 必须出现在 ``haystack`` 中的子串。
        label: 可读性更好的人类可读标签。
    """
    if needle not in haystack:
        prefix = label or "缺少子串"
        _fail(f"{prefix}: needle={needle!r}")


def expect_raises(
    exc_type: type[BaseException],
    func: AbstractContextManager[Any] | Any,
    *args: Any,
    label: str = "",
) -> None:
    """检查调用 ``func(*args)`` 会抛出 ``exc_type``。

    参数:
        exc_type: 必须被抛出的异常类型。
        func: 可调用对象或上下文管理器。
        *args: 转发给 ``func`` 的位置参数。
        label: 可读性更好的人类可读标签。
    """
    label_prefix = label or "抛出了错误的异常"
    try:
        result = func(*args)
    except exc_type:
        return
    if isinstance(result, BaseException):
        _fail(f"{label_prefix}: 实际抛出 {type(result).__name__}")
    _fail(label_prefix)


def expect_subset(superset: Mapping[Any, object], subset: Mapping[Any, object]) -> None:
    """检查 ``subset`` 是 ``superset`` 的子集（键与值都匹配）。

    参数:
        superset: 应该包含 ``subset`` 中全部条目的映射。
        subset: 必须以相同的值出现在 ``superset`` 中的条目。
    """
    for key, expected in subset.items():
        if key not in superset:
            _fail(f"缺少键 {key!r}")
        expect_equal(superset[key], expected, f"键 {key!r} 对应的值")


def expect_isinstance(value: object, types: type | tuple[type, ...], label: str = "") -> None:
    """检查 ``value`` 是 ``types`` 的实例。

    参数:
        value: 待检查类型的对象。
        types: 允许的类型或类型元组。
        label: 可读性更好的人类可读标签。
    """
    if not isinstance(value, types):
        prefix = label or "类型不匹配"
        _fail(f"{prefix}: 实际类型={type(value).__name__}")


def expect_approx(actual: float, expected: float, abs_tol: float = 1e-9, label: str = "") -> None:
    """检查 ``actual`` 与 ``expected`` 的差值不超过 ``abs_tol``。

    参数:
        actual: 待测的数值。
        expected: 参考值。
        abs_tol: 比较所用的绝对容差。
        label: 可读性更好的人类可读标签。
    """
    if abs(actual - expected) > abs_tol:
        prefix = label or "值未近似相等"
        _fail(f"{prefix}: actual={actual!r} expected={expected!r} abs_tol={abs_tol}")


def expect_all_in(items: Iterable[object], container: Iterable[object], label: str = "") -> None:
    """检查 ``items`` 中的每个元素都属于 ``container``。

    参数:
        items: 必须全部出现在 ``container`` 中的元素。
        container: 应该包含每一个元素的可迭代对象。
        label: 可读性更好的人类可读标签。
    """
    members = list(container)
    for item in items:
        if item not in members:
            prefix = label or "缺少元素"
            _fail(f"{prefix}: item={item!r}")


def expect_seq_equal(
    actual: Sequence[object],
    expected: Sequence[object],
    label: str = "",
) -> None:
    """检查两个序列长度相等且对应元素相等。

    参数:
        actual: 被测单元产生的序列。
        expected: 参考序列。
        label: 可读性更好的人类可读标签。
    """
    expect_equal(list(actual), list(expected), label or "序列不匹配")
