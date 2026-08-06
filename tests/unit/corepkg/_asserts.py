# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``tests/unit/core`` 测试模块共用的断言辅助函数。

这些辅助函数取代裸露的 ``assert`` 语句，让测试既能满足 Ruff 的
``S101`` 规则，又能提供比内置 ``assert`` 更丰富的失败诊断信息。
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Any, Callable, NoReturn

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
    """检查 ``condition`` 为真值(truthy)。
    参数:
        condition: 测试通过所必须成立的谓词。
        label: ``condition`` 为假值时暴露的诊断信息。
    """
    if not condition:
        _fail(label or "条件为假")


def expect_false(condition: object, label: str = "") -> None:
    """检查 ``condition`` 为假值(falsy)。
    参数:
        condition: 必须为假值的谓词。
        label: ``condition`` 为真值时暴露的诊断信息。
    """
    if condition:
        _fail(label or "条件为真")


def expect_is(actual: object, expected: object, label: str = "") -> None:
    """检查身份相等(``actual is expected``)。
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
        threshold: 下界(不含)。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual > threshold:
        _fail(label)


def expect_lt(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual < threshold``。

    参数:
        actual: 待测的数值。
        threshold: 上界(不含)。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual < threshold:
        _fail(label)


def expect_ge(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual >= threshold``。

    参数:
        actual: 待测的数值。
        threshold: 下界(含)。
        label: 谓词失败时暴露的诊断信息。
    """
    if not actual >= threshold:
        _fail(label)


def expect_le(actual: float, threshold: float, label: str) -> None:
    """检查 ``actual <= threshold``。

    参数:
        actual: 待测的数值。
        threshold: 上界(含)。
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
    """检查 ``subset`` 是 ``superset`` 的子集(键与值都匹配)。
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


# -----------------------------------------------------------------------
# 源码静态检查辅助 (测试代码侵入式 check 函数体)
# -----------------------------------------------------------------------
#
# 用途: 某些 "行为" 测试无法通过 mock 验证 (e.g. 缺失的数据库 / SDK),
# 但能用 AST 静态检查源码行为 (e.g. "函数体内不应出现 f-string 拼接用户输入").
#
# 决策日志:
# - 不用正则: docstring 里也会出现相似文本, 正则容易误判 docstring.
#   AST 只走真实语句节点, 完全排除 docstring 干扰.
# - 接口设计: 接受 ``pred`` 谓词, 让调用方自描述 "什么模式被视为非法".
#   这样未来扩展 (比如 "禁止出现 var.lower() 出现在 substring 检测中")
#   不需要新增 helper 函数.


def assert_function_body_no_match(
    func: Any,
    pred: Callable[[ast.AST], bool],
    *,
    description: str,
    qualname: str | None = None,
) -> None:
    """AST 走 ``func`` 函数体, 任何节点满足 ``pred`` 即断言失败.

    参数:
        func: 被检查的函数 / 方法.
        pred: 谓词, 接受 ``ast.AST`` 节点, 命中 "非法" 返回 True.
        description: 失败信息中可读的语义描述 (eg. "f-string 拼接 sql").
        qualname: 可选显示名 (默认用 ``func.__qualname__``).

    抛出:
        AssertionError: 任一函数体节点命中 ``pred`` 即抛出, 包含行号定位.
    """
    import inspect as _inspect
    import textwrap as _textwrap

    raw = _inspect.getsource(func)
    source = _textwrap.dedent(raw)
    tree = ast.parse(source)

    func_def = tree.body[0]
    if not isinstance(func_def, (ast.FunctionDef, ast.AsyncFunctionDef)):
        _fail(
            f"{description}: 给定的不是函数 / 协程函数, "
            f"得到 {type(func_def).__name__}"
        )

    matched_line: int | None = None
    for node in ast.walk(func_def):
        if pred(node):
            matched_line = getattr(node, "lineno", None)
            break

    if matched_line is not None:
        name = qualname or getattr(func, "__qualname__", repr(func))
        _fail(
            f"{description}: {name} 函数体内出现非法模式 (行号={matched_line})"
        )


def assert_function_body_no_fstring_with_interp(
    func: Any,
    target_name: str,
    *,
    qualname: str | None = None,
) -> None:
    """快捷封装: 函数体内不应有形如 ``target_name = f"...{...}..."`` 的赋值.

    参数:
        func: 被检查函数.
        target_name: 被赋值的变量名 (eg. ``"count_sql"``).
        qualname: 可选显示名.

    用于防止历史 buggy 的 f-string 隐式拼接回归, 例如 P0-6 修复后
    ``count_sql = f"SELECT COUNT(*) FROM ({sql}) AS _t"`` 绝不再出现.

    比正则更可靠: AST 只走真实语句节点, 自动排除 docstring 里的同字符串.
    """
    def _pred(node: ast.AST) -> bool:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == target_name
            and isinstance(node.value, ast.JoinedStr)
        ):
            for child in ast.walk(node.value):
                if isinstance(child, ast.FormattedValue):
                    return True
        return False

    assert_function_body_no_match(
        func,
        _pred,
        description=f"不应出现 {target_name!r} 的 f-string 拼接赋值",
        qualname=qualname,
    )
