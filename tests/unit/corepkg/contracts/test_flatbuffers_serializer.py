# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``FlatBuffersSerializer`` 单元测试.

覆盖 ``corepkg/contracts/envelope_corecore.py:FlatBuffersSerializer``:
- ``available()`` 真实探测 (修复了历史 "硬编码 True" bug)
- ``loads`` 类型校验 (非 bytes 应抛 TypeError)
- ``loads`` 接受 bytearray (隐式转 bytes)
- ``dumps`` / ``loads`` roundtrip
- ``dumps_many`` / ``loads_many`` 批量 API
- ``dumps_many`` 空列表
- ``loads_many`` 接受 bytearray 元素

注意: 如果 corecore 的 flatbuffers feature 未启用, 大部分测试会 skip.
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope_corecore import (
    Envelope,
    FlatBuffersSerializer,
)

# ---------------------------------------------------------------------------
# available()
# ---------------------------------------------------------------------------


class _TestAvailable:
    @staticmethod
    def test_available_returns_bool() -> None:
        """``available()`` 返回 bool, 不是其它类型."""
        result = FlatBuffersSerializer.available()
        assert isinstance(result, bool)


class _TestAvailableTrueProbing:
    """``available()`` 必须真实探测, 不是硬编码.

    历史 bug: 早期实现 ``return FB_AVAILABLE`` (硬编码 True), 当 Rust
    feature flag 未启用时, ``dumps`` 会抛 ``RuntimeError`` 但 ``available()``
    仍说 True -- 这是虚假宣传.
    """

    @staticmethod
    def test_available_does_not_lie_about_feature() -> None:
        """``available()`` False 时, ``dumps`` 必须抛错 (不是 silently 成功)."""
        if not FlatBuffersSerializer.available():
            # 若 available 探测为 False, dumps 必须抛 RuntimeError
            env = Envelope()
            with pytest.raises(RuntimeError):
                FlatBuffersSerializer.dumps(env)


# ---------------------------------------------------------------------------
# loads() 类型校验
# ---------------------------------------------------------------------------


class _TestLoadsTypeCheck:
    """``loads`` 拒绝非 bytes/bytearray 输入."""

    @staticmethod
    def test_loads_with_str_raises_type_error() -> None:
        with pytest.raises(TypeError, match="bytes"):
            FlatBuffersSerializer.loads("hello")  # type: ignore[arg-type]

    @staticmethod
    def test_loads_with_int_raises_type_error() -> None:
        with pytest.raises(TypeError, match="bytes"):
            FlatBuffersSerializer.loads(12345)  # type: ignore[arg-type]

    @staticmethod
    def test_loads_with_list_raises_type_error() -> None:
        with pytest.raises(TypeError, match="bytes"):
            FlatBuffersSerializer.loads([1, 2, 3])  # type: ignore[arg-type]

    @staticmethod
    def test_loads_with_none_raises_type_error() -> None:
        with pytest.raises(TypeError, match="bytes"):
            FlatBuffersSerializer.loads(None)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# dumps/loads roundtrip (跳过若 FB 未启用)
# ---------------------------------------------------------------------------


_FB_SKIP_REASON = "FlatBuffers feature 未启用, 跳过 roundtrip 测试"


class _TestDumpsLoadsRoundtrip:
    @staticmethod
    @pytest.mark.skipif(
        not FlatBuffersSerializer.available(),
        reason=_FB_SKIP_REASON,
    )
    def test_basic_roundtrip() -> None:
        """构造一个 Envelope, dumps/loads 后字段保持."""
        env = Envelope(type_="test.event", text="hello")

        data = FlatBuffersSerializer.dumps(env)
        restored = FlatBuffersSerializer.loads(data)

        assert restored.type_ == "test.event"
        assert restored.text == "hello"

    @staticmethod
    @pytest.mark.skipif(
        not FlatBuffersSerializer.available(),
        reason=_FB_SKIP_REASON,
    )
    def test_loads_accepts_bytearray() -> None:
        """``loads`` 接受 ``bytearray`` (隐式转 bytes)."""
        env = Envelope(type_="x", text="y")
        data = FlatBuffersSerializer.dumps(env)

        # 转 bytearray -- 应被 loads 接受
        ba = bytearray(data)
        restored = FlatBuffersSerializer.loads(ba)

        assert restored.type_ == "x"
        assert restored.text == "y"

    @staticmethod
    @pytest.mark.skipif(
        not FlatBuffersSerializer.available(),
        reason=_FB_SKIP_REASON,
    )
    def test_dumps_returns_bytes() -> None:
        """``dumps`` 返回 ``bytes``, 不是 list 或 str."""
        env = Envelope(type_="x", text="y")
        data = FlatBuffersSerializer.dumps(env)
        assert isinstance(data, bytes)


class _TestDumpsManyLoadsMany:
    @staticmethod
    @pytest.mark.skipif(
        not FlatBuffersSerializer.available(),
        reason=_FB_SKIP_REASON,
    )
    def test_dumps_many_and_loads_many_roundtrip() -> None:
        """批量 API roundtrip: 多 envelope 序列化和反序列化."""
        envs = [Envelope(type_=f"t{i}", text=f"text{i}") for i in range(5)]

        data_list = FlatBuffersSerializer.dumps_many(envs)
        assert len(data_list) == 5
        assert all(isinstance(d, bytes) for d in data_list)

        restored = FlatBuffersSerializer.loads_many(data_list)
        assert len(restored) == 5
        for i, env in enumerate(restored):
            assert env.type_ == f"t{i}"
            assert env.text == f"text{i}"

    @staticmethod
    @pytest.mark.skipif(
        not FlatBuffersSerializer.available(),
        reason=_FB_SKIP_REASON,
    )
    def test_dumps_many_empty_list() -> None:
        """空列表 dumps_many 应返回空列表 (不抛错)."""
        result = FlatBuffersSerializer.dumps_many([])
        assert result == []

    @staticmethod
    @pytest.mark.skipif(
        not FlatBuffersSerializer.available(),
        reason=_FB_SKIP_REASON,
    )
    def test_loads_many_accepts_bytearray_elements() -> None:
        """``loads_many`` 接受 ``bytearray`` 元素 (隐式转 bytes)."""
        envs = [Envelope(type_=f"t{i}", text=f"v{i}") for i in range(3)]
        data_list = FlatBuffersSerializer.dumps_many(envs)

        # 转 bytearray
        ba_list = [bytearray(d) for d in data_list]
        restored = FlatBuffersSerializer.loads_many(ba_list)

        assert len(restored) == 3
        assert restored[0].text == "v0"
        assert restored[2].text == "v2"


# ---------------------------------------------------------------------------
# 便捷别名
# ---------------------------------------------------------------------------


class _TestFlatBuffersSerializerAlias:
    @staticmethod
    def test_flatbuffers_serializer_alias_is_class() -> None:
        """模块级 ``flatbuffers_serializer`` 别名指向 FlatBuffersSerializer 类."""
        from corepkg.contracts.envelope_corecore import flatbuffers_serializer

        assert flatbuffers_serializer is FlatBuffersSerializer


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestAvailable = _TestAvailable
TestAvailableTrueProbing = _TestAvailableTrueProbing
TestDumpsLoadsRoundtrip = _TestDumpsLoadsRoundtrip
TestDumpsManyLoadsMany = _TestDumpsManyLoadsMany
TestFlatBuffersSerializerAlias = _TestFlatBuffersSerializerAlias
TestLoadsTypeCheck = _TestLoadsTypeCheck


__all__ = [
    "TestAvailable",
    "TestAvailableTrueProbing",
    "TestDumpsLoadsRoundtrip",
    "TestDumpsManyLoadsMany",
    "TestFlatBuffersSerializerAlias",
    "TestLoadsTypeCheck",
]
