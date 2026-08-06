# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``EnvelopeStorageAdapter`` 单元测试.

覆盖 ``corepkg/storage/envelope_storage.py`` 中所有方法:
- put / get / delete
- format_name / fmt / serializer / storage 属性
- from_storage 工厂方法
- 不同序列化格式 (json / flatbuffers)
- 不存在 key 的 get 返回 None
- 重复 put 覆盖语义
"""

from __future__ import annotations

from typing import Any

import pytest

from corepkg.contracts.envelope_corecore import Envelope
from corepkg.runtime.ports import Storage
from corepkg.serialization import SerializationFormat
from corepkg.storage.envelope_storage import EnvelopeStorageAdapter


class _InMemoryStorage(Storage):
    """测试用 in-memory Storage (满足 save/load/delete 协议)."""

    def __init__(self) -> None:
        self._store: dict[str, bytes] = {}

    async def save(self, key: str, data: Any) -> None:
        if not isinstance(data, (bytes, bytearray)):
            msg = f"_InMemoryStorage 仅存 bytes, got {type(data).__name__}"
            raise TypeError(msg)
        self._store[key] = bytes(data)

    async def load(self, key: str) -> Any | None:
        return self._store.get(key)

    async def delete(self, key: str) -> None:
        self._store.pop(key, None)


def _make_env(text: str = "hello", env_type: str = "test.event") -> Envelope:
    return Envelope(type_=env_type, text=text)


# ---------------------------------------------------------------------------
# 基本 round-trip
# ---------------------------------------------------------------------------


class _TestEnvelopeStorageAdapterJson:
    @staticmethod
    async def test_put_and_get_roundtrip_json() -> None:
        """JSON 格式: put 一个 envelope, get 拿回同样的 envelope."""
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage, fmt=SerializationFormat.JSON)
        env = _make_env("hello world")

        await adapter.put("k1", env)
        restored = await adapter.get("k1")

        assert restored is not None
        assert restored.text == "hello world"
        assert restored.type_ == "test.event"

    @staticmethod
    async def test_default_format_is_json() -> None:
        """未指定 fmt 时默认 JSON."""
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)
        assert adapter.fmt is SerializationFormat.JSON
        assert adapter.format_name == "json"

    @staticmethod
    async def test_fmt_string_normalized_to_enum() -> None:
        """``fmt="json"`` 字符串被规范化为 SerializationFormat 枚举."""
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage, fmt="json")
        assert adapter.fmt is SerializationFormat.JSON


class _TestEnvelopeStorageAdapterFlatBuffers:
    """FlatBuffers 格式 roundtrip -- 依赖 corecore flatbuffers feature.

    若 corecore 未启用 flatbuffers feature, 整个类被 skip (在 conftest 或本文件
    顶部检测并 mark).
    """

    @staticmethod
    async def test_put_and_get_roundtrip_flatbuffers() -> None:
        """FlatBuffers 格式: put 一个 envelope, get 拿回同样的 envelope."""
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage, fmt=SerializationFormat.FLATBUFFERS)
        env = _make_env("fb data", env_type="fb.event")

        await adapter.put("fb1", env)
        restored = await adapter.get("fb1")

        assert restored is not None
        assert restored.text == "fb data"
        assert restored.type_ == "fb.event"

    @staticmethod
    async def test_flatbuffers_format_name() -> None:
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage, fmt=SerializationFormat.FLATBUFFERS)
        assert adapter.format_name == "flatbuffers"


# 检测 FlatBuffers 是否可用, 不在则 skip 整个类
_FLATBUFFERS_AVAILABLE = False
try:
    from corepkg.contracts.envelope_corecore import FlatBuffersSerializer

    _FLATBUFFERS_AVAILABLE = FlatBuffersSerializer.available()
except Exception:
    _FLATBUFFERS_AVAILABLE = False

_FB_SKIP_REASON = "FlatBuffers feature 未启用, 跳过 FB 相关测试"

if not _FLATBUFFERS_AVAILABLE:

    @pytest.mark.skip(reason=_FB_SKIP_REASON)
    def _skip_marker():
        pass

    _TestEnvelopeStorageAdapterFlatBuffers.test_put_and_get_roundtrip_flatbuffers = (
        pytest.mark.skip(reason=_FB_SKIP_REASON)(
            _TestEnvelopeStorageAdapterFlatBuffers.test_put_and_get_roundtrip_flatbuffers
        )
    )
    _TestEnvelopeStorageAdapterFlatBuffers.test_flatbuffers_format_name = pytest.mark.skip(
        reason=_FB_SKIP_REASON
    )(_TestEnvelopeStorageAdapterFlatBuffers.test_flatbuffers_format_name)


class _TestEnvelopeStorageAdapterMissing:
    @staticmethod
    async def test_get_missing_returns_none() -> None:
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)
        assert await adapter.get("missing") is None

    @staticmethod
    async def test_delete_missing_no_error() -> None:
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)
        # 不存在的 key 调用 delete 不应抛错
        await adapter.delete("missing")


class _TestEnvelopeStorageAdapterOverwrite:
    @staticmethod
    async def test_put_overwrites_existing() -> None:
        """第二次 put 同一 key 应覆盖 (而非 append 或保留两份)."""
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)

        env1 = _make_env("first")
        await adapter.put("k", env1)

        env2 = _make_env("second")
        await adapter.put("k", env2)

        restored = await adapter.get("k")
        assert restored is not None
        assert restored.text == "second", "put 应覆盖而非追加"

    @staticmethod
    async def test_delete_then_get_returns_none() -> None:
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)
        env = _make_env("ephemeral")

        await adapter.put("k", env)
        await adapter.delete("k")
        assert await adapter.get("k") is None


class _TestEnvelopeStorageAdapterProperties:
    @staticmethod
    def test_storage_property_returns_inner() -> None:
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)
        assert adapter.storage is storage

    @staticmethod
    def test_serializer_property_returns_instance() -> None:
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage)
        # 应返回 EnvelopeSerializer 实例 (而不是 None)
        assert adapter.serializer is not None
        assert hasattr(adapter.serializer, "dumps")
        assert hasattr(adapter.serializer, "loads")

    @staticmethod
    def test_format_properties_consistent() -> None:
        """``fmt`` (枚举) 和 ``format_name`` (字符串) 应一致."""
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter(storage=storage, fmt=SerializationFormat.FLATBUFFERS)
        assert adapter.format_name == adapter.fmt.value


class _TestEnvelopeStorageAdapterFromStorage:
    @staticmethod
    async def test_from_storage_creates_working_adapter() -> None:
        """``from_storage`` 工厂方法应返回一个可用的 adapter.

        ``auto()`` 根据 ``FlatBuffersSerializer.available()`` 真实探测选 JSON 或
        FlatBuffers. 此处验证: 不管选哪种, 都应能正常 put/get.
        """
        from corepkg.contracts.envelope_corecore import FlatBuffersSerializer

        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter.from_storage(storage)
        assert adapter is not None
        assert adapter.storage is storage

        # 真正能 put / get -- format 由运行时探测决定
        env = _make_env("via factory")
        await adapter.put("k", env)
        restored = await adapter.get("k")
        assert restored is not None
        assert restored.text == "via factory"
        # 格式应与 auto() 选的一致 (FB 或 JSON)
        if FlatBuffersSerializer.available():
            assert adapter.fmt is SerializationFormat.FLATBUFFERS
        else:
            assert adapter.fmt is SerializationFormat.JSON


class _TestEnvelopeStorageAdapterCrossFormat:
    @staticmethod
    async def test_json_data_cannot_be_loaded_by_flatbuffers() -> None:
        """JSON 写入的数据用 FlatBuffers adapter 反序列化不应成功 roundtrip.

        设计上, 不同 fmt 之间不保证互通. 这里测的是行为隔离契约:
        - 用 JSON adapter put
        - 用 FlatBuffers adapter load (假设 storage 共享)
        - load 可能成功也可能抛 ValueError -- 关键是 *不应* 拿到原文本
        """
        storage = _InMemoryStorage()
        json_adapter = EnvelopeStorageAdapter(storage=storage, fmt="json")
        fb_adapter = EnvelopeStorageAdapter(storage=storage, fmt="flatbuffers")

        env = _make_env("cross-fmt-test")
        await json_adapter.put("k", env)

        # FlatBuffers 试图解码 JSON bytes -- 应该抛错或返回乱码,
        # 但绝不能 "完全相同" 还原 (因为底层解析器对结构假设不同).
        with pytest.raises((ValueError, RuntimeError, TypeError)):
            fb_adapter.serializer.loads(storage._store["k"])


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestEnvelopeStorageAdapterJson = _TestEnvelopeStorageAdapterJson
TestEnvelopeStorageAdapterFlatBuffers = _TestEnvelopeStorageAdapterFlatBuffers
TestEnvelopeStorageAdapterMissing = _TestEnvelopeStorageAdapterMissing
TestEnvelopeStorageAdapterOverwrite = _TestEnvelopeStorageAdapterOverwrite
TestEnvelopeStorageAdapterProperties = _TestEnvelopeStorageAdapterProperties
TestEnvelopeStorageAdapterFromStorage = _TestEnvelopeStorageAdapterFromStorage
TestEnvelopeStorageAdapterCrossFormat = _TestEnvelopeStorageAdapterCrossFormat


__all__ = [
    "TestEnvelopeStorageAdapterCrossFormat",
    "TestEnvelopeStorageAdapterFlatBuffers",
    "TestEnvelopeStorageAdapterFromStorage",
    "TestEnvelopeStorageAdapterJson",
    "TestEnvelopeStorageAdapterMissing",
    "TestEnvelopeStorageAdapterOverwrite",
    "TestEnvelopeStorageAdapterProperties",
]
