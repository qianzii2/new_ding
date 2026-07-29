# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 存储适配器

将序列化层与 Storage 协议集成，支持配置化的序列化格式。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from corepkg.runtime.logging import get_logger
from corepkg.serialization import EnvelopeSerializer, SerializationFormat

if TYPE_CHECKING:
    from corepkg.runtime.ports import Storage

logger = get_logger(__name__)


class EnvelopeStorageAdapter:
    """Envelope 存储适配器.

    包装 Storage 协议，自动进行 Envelope 的序列化/反序列化。

    支持配置序列化格式：
    - "json": msgspec JSON（默认）
    - "flatbuffers": FlatBuffers 二进制（需要 corecore 启用 flatbuffers feature）

    Attributes:
        storage: 底层存储
        serializer: 序列化器

    Example:
        from corepkg.runtime.ports import Storage
        from corepkg.storage.envelope_storage import EnvelopeStorageAdapter

        # 创建适配器
        adapter = EnvelopeStorageAdapter(storage=my_storage, format="flatbuffers")

        # 存储 Envelope
        await adapter.put("key", envelope)

        # 读取 Envelope
        env = await adapter.get("key")
    """

    def __init__(
        self,
        storage: Storage,
        format: SerializationFormat | str = SerializationFormat.JSON,
    ) -> None:
        """初始化适配器.

        Args:
            storage: 底层存储
            format: 序列化格式
        """
        self._storage = storage
        self._serializer = EnvelopeSerializer(format=format)
        self._format = SerializationFormat(format) if isinstance(format, str) else format

    @property
    def storage(self) -> Storage:
        """底层存储."""
        return self._storage

    @property
    def serializer(self) -> EnvelopeSerializer:
        """序列化器."""
        return self._serializer

    @property
    def format(self) -> SerializationFormat:
        """序列化格式."""
        return self._format

    @property
    def format_name(self) -> str:
        """序列化格式名称."""
        return self._format.value

    async def put(self, key: str, env: object) -> None:
        """存储 Envelope.

        Args:
            key: 存储键
            env: Envelope 实例
        """
        data = self._serializer.dumps(env)
        await self._storage.set(key, data)
        logger.debug(
            "envelope stored | key=%s | format=%s | size=%d",
            key,
            self._format.value,
            len(data),
        )

    async def get(self, key: str) -> object | None:
        """读取 Envelope.

        Args:
            key: 存储键

        Returns:
            Envelope 实例或 None（如果不存在）
        """
        data = await self._storage.get(key)
        if data is None:
            return None
        return self._serializer.loads(data)

    async def delete(self, key: str) -> None:
        """删除 Envelope.

        Args:
            key: 存储键
        """
        await self._storage.delete(key)

    @classmethod
    def from_storage(cls, storage: Storage) -> EnvelopeStorageAdapter:
        """从已有 Storage 创建适配器（自动选择格式）.

        Args:
            storage: 底层存储

        Returns:
            EnvelopeStorageAdapter 实例
        """
        serializer = EnvelopeSerializer.auto()
        return cls(storage=storage, format=serializer.format.value)


__all__ = ["EnvelopeStorageAdapter"]
