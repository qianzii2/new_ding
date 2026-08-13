# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``EnvelopeStorageAdapter`` 单元测试.

覆盖 ``corepkg/storage/envelope_storage.py`` 中所有方法:
- put / get / delete
- format_name / fmt / serializer / storage 属性
- from_storage 工厂方法
- JSON 序列化格式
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
        adapter = EnvelopeStorageAdapter(storage=storage, fmt=SerializationFormat.JSON)
        assert adapter.format_name == adapter.fmt.value


class _TestEnvelopeStorageAdapterFromStorage:
    @staticmethod
    async def test_from_storage_creates_working_adapter() -> None:
        """``from_storage`` 工厂方法应返回一个可用的 adapter.

        ``auto()`` 现在恒选 JSON (FlatBuffers 已删除). 此处验证能正常 put/get.
        """
        storage = _InMemoryStorage()
        adapter = EnvelopeStorageAdapter.from_storage(storage)
        assert adapter is not None
        assert adapter.storage is storage
        assert adapter.fmt is SerializationFormat.JSON

        # 真正能 put / get
        env = _make_env("via factory")
        await adapter.put("k", env)
        restored = await adapter.get("k")
        assert restored is not None
        assert restored.text == "via factory"


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestEnvelopeStorageAdapterJson = _TestEnvelopeStorageAdapterJson
TestEnvelopeStorageAdapterMissing = _TestEnvelopeStorageAdapterMissing
TestEnvelopeStorageAdapterOverwrite = _TestEnvelopeStorageAdapterOverwrite
TestEnvelopeStorageAdapterProperties = _TestEnvelopeStorageAdapterProperties
TestEnvelopeStorageAdapterFromStorage = _TestEnvelopeStorageAdapterFromStorage


__all__ = [
    "TestEnvelopeStorageAdapterFromStorage",
    "TestEnvelopeStorageAdapterJson",
    "TestEnvelopeStorageAdapterMissing",
    "TestEnvelopeStorageAdapterOverwrite",
    "TestEnvelopeStorageAdapterProperties",
]
