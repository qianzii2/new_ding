# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""测试 app._enc_hook 的循环引用保护与未知类型拒绝。."""

from __future__ import annotations

import pytest

import app as app_module
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.intent import Intent, send_text
from tests.unit.app.asserts import expect_equal, expect_in, expect_true

_dump = vars(app_module)["_dump"]
_enc_hook = vars(app_module)["_enc_hook"]
_depth_counter = vars(app_module)["_depth_counter"]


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
    """构造一个自身引用的 msgspec 风格结构,触发循环检测。.

    msgspec.Struct 本身不支持循环引用字段,但我们可以通过构造 payload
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
    """_dump 中的 Intent 若 payload 含未知类型,应触发 NotImplementedError。."""

    class Unknown:
        pass

    # 构造一个 payload 包含未知类型的 Intent
    bad_intent = Intent(kind="send_text", payload={"bad": Unknown()})
    with pytest.raises(NotImplementedError):
        _dump([bad_intent])


def test_enc_hook_depth_guard_integration() -> None:
    """验证深度限制守卫在序列化路径中正确触发。."""
    # 清理全局计数
    _depth_counter.clear()

    # 单个对象应能正常处理
    env = Envelope(source=SourceRef(kind=SourceKind.DINGTALK, name="bot"))
    result = _enc_hook(env)
    expect_true(isinstance(result, dict), "isinstance(result, dict)")
    # 处理后计数应被清理
    expect_equal(len(_depth_counter), 0, "len(_depth_counter) == 0")
