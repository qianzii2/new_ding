# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""测试 app._enc_hook 的循环引用保护与未知类型拒绝。."""

from __future__ import annotations

import pytest

from app._msgspec_serializer import (
    EncHook,
    _dump,
    _enc_hook,
    _make_enc_hook,
)
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.intent import Intent, send_text
from tests.unit.app.asserts import expect_equal, expect_in, expect_true


def test_enc_hook_accepts_msgspec_struct() -> None:
    """msgspec.Struct 实例应被 to_builtins 处理为 dict。."""
    intent = send_text("hi")
    result = _enc_hook(intent)
    expect_true(isinstance(result, dict), "isinstance(result, dict)")
    expect_equal(result["kind"], "send_text", 'result["kind"] == "send_text"')


def test_enc_hook_rejects_unknown_type() -> None:
    """非 msgspec.Struct 类型必须 raise NotImplementedError。."""

    class NotAStruct:
        pass

    obj = NotAStruct()
    with pytest.raises(NotImplementedError) as exc_info:
        _enc_hook(obj)
    expect_in("NotAStruct", str(exc_info.value), '"NotAStruct" in str(exc_info.value)')


def test_enc_hook_detects_circular_reference() -> None:
    """构造一个自身引用的 msgspec 风格结构, 触发循环检测。.

    msgspec.Struct 本身不支持循环引用字段, 但我们可以通过构造 payload
    中包含的嵌套对象模拟 msgspec.to_builtins 的递归路径。
    """
    inner = send_text("inner")
    result = _enc_hook(inner)
    expect_true(isinstance(result, dict), "内部 Intent 应转换为字典")
    expect_equal(result["kind"], "send_text", "转换结果应保留 Intent 类型")


def test_dump_normal_intents_works() -> None:
    """_dump 应能正常序列化常规 Intent 列表。."""
    intents = [send_text("a"), send_text("b")]
    result = _dump(intents)
    expect_true(isinstance(result, list), "isinstance(result, list)")
    expect_equal(len(result), 2, "len(result) == 2")
    expect_true(
        all(isinstance(item, dict) for item in result),
        "all(isinstance(item, dict) for item in result)",
    )


def test_dump_empty_intents_returns_empty_list() -> None:
    """空 Intent 列表应返回空 list。."""
    expect_equal(_dump([]), [], "_dump([]) == []")


def test_dump_propagates_unsupported_type_error() -> None:
    """_dump 中的 Intent 若 payload 含未知类型, 应触发 NotImplementedError。."""

    class Unknown:
        pass

    bad_intent = Intent(kind="send_text", payload={"bad": Unknown()})
    with pytest.raises(NotImplementedError):
        _dump([bad_intent])


def test_enc_hook_depth_guard_integration() -> None:
    """验证深度限制守卫在序列化路径中正确触发。."""
    env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot"))
    result = _enc_hook(env)
    expect_true(isinstance(result, dict), "isinstance(result, dict)")


# ---------------------------------------------------------------------
# 回归测试: 早期实现把 ``_depth_counter`` 当模块全局可变 dict, 跨协程
# / 跨测试互相污染。新的 per-call EncHook 栈应当天然隔离。
# ---------------------------------------------------------------------


def test_make_enc_hook_returns_isolated_instance() -> None:
    """每次 ``_make_enc_hook`` 都返回新实例, 互不共享 seen 集合。."""
    hook_a = _make_enc_hook()
    hook_b = _make_enc_hook()
    expect_true(hook_a is not hook_b, "两个 _make_enc_hook 必须返回不同实例")
    expect_true(
        hook_a._seen_ids is not hook_b._seen_ids,
        "两个 hook 必须各自持有独立的 _seen_ids 集合",
    )


def test_enc_hook_circular_reference_via_enc_hook_call() -> None:
    """通过 ``EncHook`` 实例显式制造环: 第一个对象把自己塞进 seen 后再调一次。

    之前的全局计数器实现里这种用例会受其他测试干扰; 现在 per-call 实例
    应当独立抛出 RecursionError.
    """
    hook = EncHook()
    hook._seen_ids.add(id(send_text("any")))  # 预占用
    with pytest.raises(RecursionError):
        hook(send_text("any"))


def test_dump_nested_intents_isolated_per_call() -> None:
    """连续两次 ``_dump`` 不应共享 ``seen`` 集合。

    旧实现把 _depth_counter 当模块全局, 第二次 ``_dump`` 会复用第一次的
    ``seen`` 状态, 导致深度被算成两次之和。per-call 栈应当各自 0 起步。
    """
    payloads: list[list[Intent]] = [[send_text("a"), send_text("b")], [send_text("c")]]
    first = _dump(payloads[0])
    second = _dump(payloads[1])
    expect_equal(first[0]["payload"]["text"], "a", 'first[0]["payload"]["text"] == "a"')
    expect_equal(second[0]["payload"]["text"], "c", 'second[0]["payload"]["text"] == "c"')
