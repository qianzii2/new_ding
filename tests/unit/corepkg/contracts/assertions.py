# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""core/contracts 测试用的 typed assertion helpers.

这些 helper 封装了语义消息模型相关的常用断言,避免测试里直接出现 ``assert``
与盲 ``try`` 块,同时保留测试语义.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from corepkg.contracts.envelope import Envelope, MsgKind, SemanticMeta, SourceKind, SourceRef

if TYPE_CHECKING:
    from collections.abc import Callable

    from corepkg.contracts.rule import Rule
    from corepkg.contracts.semantic import SemanticTopic, TopicRegistry

# 运行时使用 re.compile / re.search,放到顶层 import。
import re

#: ``Envelope`` 工厂默认生成 id 长度(参见 ``corepkg.runtime.ids.new_envelope_id``).
EXPECTED_ENVELOPE_ID_LEN: int = 12


def noop_handler(_env: object) -> None:
    """``TopicRegistry`` 测试用占位 handler,显式忽略入参."""


def env_factory(
    text: str = "",
    type_: str = "t",
    kind: MsgKind | None = None,
    source_kind: SourceKind | None = None,
    source_name: str = "bot",
) -> Envelope:
    """构造 ``Envelope`` 的统一工厂.

    ``kind`` 缺省时取 ``MsgKind.TEXT``;``source_kind`` 为 ``None`` 时 ``source``
    字段置 ``None``,非 ``None`` 时构造 ``SourceRef``.

    Returns:
        Envelope: 按参数构造的 ``Envelope`` 实例.
    """
    resolved_kind = kind if kind is not None else MsgKind.TEXT
    source: SourceRef | None = None
    if source_kind is not None:
        source = SourceRef(kind=source_kind, name=source_name)
    return Envelope(type=type_, text=text, msg_kind=resolved_kind, source=source)


def expect_match(actual: re.Match[str] | None, group: int = 0) -> str:
    """断言 ``actual`` 是 ``re.Match`` 并返回指定捕获组内容.

    Returns:
        str: 期望捕获组对应的文本.

    Raises:
        AssertionError: 当 ``actual`` 为 ``None`` 时.
    """
    if actual is None:
        msg = "expected re.Match but got None"
        raise AssertionError(msg)
    return actual.group(group)


def expect_match_or_raise(text: str, pattern: str) -> re.Match[str]:
    """对 ``text`` 用 ``pattern`` 搜索,未命中抛 ``AssertionError``.

    Returns:
        re.Match[str]: 命中后的 ``re.Match`` 对象.

    Raises:
        AssertionError: 当正则未命中时.
    """
    compiled = re.compile(pattern)
    matched = compiled.search(text)
    if matched is None:
        msg = f"pattern {pattern!r} did not match {text!r}"
        raise AssertionError(msg)
    return matched


def expect_attr_equals(actual: object, expected: object, *, label: str = "value") -> None:
    """断言 ``actual == expected``.

    Raises:
        AssertionError: 值不相等时.
    """
    if actual != expected:
        msg = f"expected {label}={expected!r}, got {actual!r}"
        raise AssertionError(msg)


def expect_attr_is(actual: object, expected: object, *, label: str = "value") -> None:
    """断言 ``actual is expected``(对象同一性).

    Raises:
        AssertionError: 对象不同时.
    """
    if actual is not expected:
        msg = f"expected {label} is {expected!r}, got {actual!r}"
        raise AssertionError(msg)


def expect_attr_is_not(actual: object, expected: object, *, label: str = "value") -> None:
    """断言 ``actual is not expected``(对象不同一性).

    Raises:
        AssertionError: 对象相同时.
    """
    if actual is expected:
        msg = f"expected {label} is not {expected!r}"
        raise AssertionError(msg)


def expect_attr_is_none(value: object, *, label: str = "value") -> None:
    """断言 ``value is None``.

    Raises:
        AssertionError: 非 ``None`` 时.
    """
    if value is not None:
        msg = f"expected {label} is None, got {value!r}"
        raise AssertionError(msg)


def expect_attr_is_empty_str(value: str, *, label: str = "value") -> None:
    """断言 ``value`` 是空字符串 ``""``.

    Raises:
        AssertionError: 非空时.
    """
    if value:
        msg = f"expected {label} is empty, got {value!r}"
        raise AssertionError(msg)


def expect_attr_truthy(value: object, *, label: str = "value") -> None:
    """断言 ``bool(value)`` 为真.

    Raises:
        AssertionError: 假值时.
    """
    if not value:
        msg = f"expected {label} truthy, got {value!r}"
        raise AssertionError(msg)


def expect_envelope_defaults(env: Envelope, *, expected_id_len: int) -> None:
    """断言 ``Envelope()`` 空构造时全部默认值."""
    expect_attr_truthy(env.id, label="env.id")
    expect_attr_equals(len(env.id), expected_id_len, label="len(env.id)")
    expect_attr_is(env.msg_kind, MsgKind.UNKNOWN, label="env.msg_kind")
    expect_attr_equals(env.hop_count, 0, label="env.hop_count")
    expect_attr_is_none(env.source, label="env.source")
    expect_attr_is_none(env.match, label="env.match")
    expect_attr_is_none(env.reply_to, label="env.reply_to")


def expect_no_match(actual: re.Match[str] | None) -> None:
    """断言 ``Rule.matches`` 返回 ``None``.

    Raises:
        AssertionError: 当 ``actual`` 非 ``None`` 时.
    """
    if actual is not None:
        msg = f"expected None match but got {actual!r}"
        raise AssertionError(msg)


def expect_topic_action(topic: SemanticTopic, expected: str) -> None:
    """断言 ``SemanticTopic.action`` 等于期望字符串,同时校验 ``version``.

    Raises:
        AssertionError: 任何字段不匹配时.
    """
    if topic.action != expected:
        msg = f"expected action={expected!r}, got {topic.action!r}"
        raise AssertionError(msg)
    if topic.version != 1:
        msg = f"expected version=1, got {topic.version}"
        raise AssertionError(msg)


def expect_frozen(target: object, attr: str = "text") -> None:
    """断言 ``target`` 实例的 ``attr`` 属性不可写(frozen=True).

    msgspec.Struct frozen=True 实例赋值会抛 ``AttributeError`` 或
    ``msgspec.ReadonlyError``(后者继承 ``AttributeError``).

    Args:
        target: 被检查的 frozen 实例(``Envelope`` / ``SemanticTopic`` 等)。
        attr: 尝试赋值的字段名.

    Raises:
        AssertionError: 当赋值未抛异常时.
    """
    try:
        setattr(target, attr, "no")
    except AttributeError:
        return
    msg = f"expected frozen, assignment to {attr} did not raise"
    raise AssertionError(msg)


def expect_meta_field_last(env_cls: type[Envelope]) -> None:
    """断言 ``Envelope.meta`` 字段在 msgspec.Struct 字段顺序末尾.

    PR-3: topic 挪入 meta, 现在是 meta 在末尾.

    Raises:
        AssertionError: 末尾字段名不等于 ``"meta"`` 时.
    """
    fields = env_cls.__struct_fields__
    last = fields[-1]
    if last != "meta":
        msg = f"expected last field 'meta', got {last!r}"
        raise AssertionError(msg)


def expect_rule_hits(
    rule: Rule,
    env: Envelope,
    *,
    expected_group: tuple[int, str] | None = None,
) -> None:
    """断言 ``rule.matches(env)`` 命中,且 ``expected_group`` 给定时校验捕获组.

    Raises:
        AssertionError: 未命中或捕获组不匹配时.
    """
    match = rule.matches(env)
    if match is None:
        msg = f"expected rule {rule!r} to match {env!r}"
        raise AssertionError(msg)
    if expected_group is not None:
        idx, expected = expected_group
        actual = match.group(idx)
        if actual != expected:
            msg = f"group({idx}) expected {expected!r}, got {actual!r}"
            raise AssertionError(msg)


def expect_rule_misses(rule: Rule, env: Envelope) -> None:
    """断言 ``rule.matches(env)`` 失败.

    Raises:
        AssertionError: 命中时.
    """
    if rule.matches(env) is not None:
        msg = f"expected rule {rule!r} to miss {env!r}"
        raise AssertionError(msg)


def expect_constant_equal(actual: str, expected: str, *, name: str) -> None:
    """断言命名空间常量等于期望字符串.

    Raises:
        AssertionError: 值不相等时.
    """
    if actual != expected:
        msg = f"expected {name}={expected!r}, got {actual!r}"
        raise AssertionError(msg)


def expect_subscribers(
    registry: TopicRegistry,
    topic: SemanticTopic,
    expected_handlers: list[Callable[..., Any]],
) -> None:
    """断言 ``TopicRegistry.subscribers(topic)`` 等于期望 handler 列表.

    Raises:
        AssertionError: 订阅者列表不一致时.
    """
    actual = list(registry.subscribers(topic))
    if actual != expected_handlers:
        msg = f"subscribers mismatch: expected {expected_handlers!r}, got {actual!r}"
        raise AssertionError(msg)


__all__ = [
    "EXPECTED_ENVELOPE_ID_LEN",
    "env_factory",
    "expect_attr_equals",
    "expect_attr_is",
    "expect_attr_is_none",
    "expect_attr_is_not",
    "expect_attr_truthy",
    "expect_constant_equal",
    "expect_envelope_defaults",
    "expect_frozen",
    "expect_match",
    "expect_match_or_raise",
    "expect_no_match",
    "expect_rule_hits",
    "expect_rule_misses",
    "expect_subscribers",
    "expect_topic_action",
    "expect_meta_field_last",
    "noop_handler",
]
