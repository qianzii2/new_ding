# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Envelope 序列化抽象层.

提供统一的 Envelope 序列化/反序列化接口 (当前仅 JSON).

历史注记 (2026-08): 本模块曾支持 FlatBuffers 二进制格式, 依赖 Rust 端
``flatbuffers`` feature 与 ``envelope_corecore.FlatBuffersSerializer``. 该
feature 从未在生产构建中启用 (默认 ``default = []``), 序列化路径恒为 JSON,
属于"名义存在、实际不可用"的历史包袱, 已随 Rust 端 flatbuffers_serde /
envelope.fbs 一并删除. 现在只保留 JSON 序列化 (基于 Rust Envelope 的
``to_json`` / ``from_json``). 若要二进制高性能序列化, 请先统一 Envelope
schema 再重新评估, 不要再照抄旧 FlatBuffers 实现.

Usage:
    from corepkg.serialization import EnvelopeSerializer

    # 序列化 (JSON)
    serializer = EnvelopeSerializer()

    data = serializer.dumps(envelope)
    env = serializer.loads(data)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from corepkg.contracts.envelope_corecore import Envelope


class SerializationFormat(Enum):
    """支持的序列化格式."""

    JSON = "json"


@dataclass
class SerializationResult:
    """序列化结果."""

    data: bytes
    format: SerializationFormat
    size: int


class EnvelopeSerializer:
    """Envelope 序列化器 (JSON).

    Example:
        from corepkg.serialization import EnvelopeSerializer

        serializer = EnvelopeSerializer()

        data = serializer.dumps(envelope)
        env = serializer.loads(data)
    """

    def __init__(self, fmt: SerializationFormat | str = SerializationFormat.JSON) -> None:
        if isinstance(fmt, str):
            fmt = SerializationFormat(fmt)
        self._fmt = fmt

    @property
    def fmt(self) -> SerializationFormat:
        """当前序列化格式."""
        return self._fmt

    @property
    def format(self) -> SerializationFormat:
        """当前序列化格式 (fmt 的别名)."""
        return self._fmt

    @property
    def available(self) -> bool:
        """指定格式是否可用."""
        return self._fmt == SerializationFormat.JSON

    @classmethod
    def auto(cls) -> EnvelopeSerializer:
        """返回可用的序列化器 (JSON)."""
        return cls(fmt=SerializationFormat.JSON)

    def dumps(self, env: Envelope) -> bytes:
        """将 Envelope 序列化为二进制 (JSON).

        使用 Rust Envelope 的 ``to_json()`` 方法, 而非 ``msgspec.json.encode``,
        因为 ``Envelope`` 是 ``corecore.Envelope`` (Rust 类型), msgspec 无法编码.
        """
        return env.to_json().encode("utf-8")

    def loads(self, data: bytes) -> Envelope:
        """从 JSON 二进制反序列化 Envelope."""
        return Envelope.from_json(data.decode("utf-8"))

    def serialize(self, env: object) -> SerializationResult:
        """带元数据的序列化结果.

        Args:
            env: Envelope 实例

        Returns:
            SerializationResult: 包含数据和元信息.
        """
        data = self.dumps(env)
        return SerializationResult(
            data=data,
            format=self._fmt,
            size=len(data),
        )

    # ============ 批量处理方法 ============

    def dumps_many(self, envs: list[object]) -> list[bytes]:
        """批量 JSON 序列化.

        Args:
            envs: Envelope 实例列表

        Returns:
            list[bytes]: 二进制数据列表.
        """
        return [env.to_json().encode("utf-8") for env in envs]

    def loads_many(self, data_list: list[bytes]) -> list[Envelope]:
        """批量 JSON 反序列化.

        Args:
            data_list: 二进制数据列表

        Returns:
            list[Envelope]: Envelope 实例列表.
        """
        return [Envelope.from_json(data.decode("utf-8")) for data in data_list]


__all__ = [
    "EnvelopeSerializer",
    "SerializationFormat",
    "SerializationResult",
]
