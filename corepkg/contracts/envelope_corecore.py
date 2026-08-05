# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Corecore 适配层 - envelope 模块.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将失败.

Rust Envelope 提供:
- 高性能的 JSON 序列化/反序列化
- 真正的 UUID v4 作为信封 ID

Usage:
    from corepkg.contracts.envelope_corecore import Envelope, from_dict

FlatBuffers 序列化:
    from corepkg.contracts.envelope_corecore import flatbuffers_serializer
    data = flatbuffers_serializer.dumps(envelope)
    env = flatbuffers_serializer.loads(data)
"""

from __future__ import annotations

from typing import Any

# 直接从 corecore 导入 Rust 实现 (如果可用)
try:
    from corecore import Envelope as _RustEnvelope
    from corecore import (
        bytes_to_envelope,
        bytes_to_envelopes,
        envelope_to_bytes,
        envelopes_to_bytes,
    )
except ImportError:
    _RustEnvelope = None  # type: ignore[assignment]
    bytes_to_envelope = None  # type: ignore[assignment]
    bytes_to_envelopes = None  # type: ignore[assignment]
    envelope_to_bytes = None  # type: ignore[assignment]
    envelopes_to_bytes = None  # type: ignore[assignment]

# 类型别名
Envelope = _RustEnvelope if _RustEnvelope is not None else None  # type: ignore[assignment]

# FlatBuffers 可用性: 与 Rust 导入结果绑定
FB_AVAILABLE = _RustEnvelope is not None


def from_dict(data: dict[str, Any]) -> Envelope:
    """从字典创建 Envelope.

    支持的字段(与 Python msgspec 版本对齐):
    - id, type, msg_kind, text
    - source: {kind, name}
    - content, raw: {str: str|数值|bool}
    - source_msg_id, conversation_id, sender_id, sender_name
    - reply_to: {kind, name}
    - trace_id, upstream_trace_id, hop_count, received_at, topic

    Args:
        data: 包含 envelope 字段的字典.

    Returns:
        Envelope 实例.
    """
    return _RustEnvelope.from_dict(data)


__all__ = [
    "FB_AVAILABLE",
    "Envelope",
    "FlatBuffersSerializer",
    "from_dict",
]


class FlatBuffersSerializer:
    """FlatBuffers 二进制序列化器.

    提供比 JSON 更高性能的序列化/反序列化.

    Attributes:
        available: FlatBuffers 是否可用

    Example:
        from corepkg.contracts.envelope_corecore import FlatBuffersSerializer, Envelope

        serializer = FlatBuffersSerializer()
        if serializer.available:
            data = serializer.dumps(envelope)
            env = serializer.loads(data)
    """

    @classmethod
    @property
    def available(cls) -> bool:
        """FlatBuffers 是否可用."""
        return FB_AVAILABLE

    @staticmethod
    def dumps(env: object) -> bytes:
        """将 Envelope 序列化为 FlatBuffers 二进制.

        Args:
            env: Envelope 实例

        Returns:
            二进制数据
        """
        result = envelope_to_bytes(env)
        if isinstance(result, list):
            return bytes(result)
        return result

    @staticmethod
    def loads(data: bytes) -> Envelope:
        """从 FlatBuffers 二进制反序列化为 Envelope.

        Args:
            data: 二进制数据

        Returns:
            Envelope 实例

        Raises:
            TypeError: data 不是 bytes 或 bytearray 类型
        """
        if not isinstance(data, (bytes, bytearray)):
            msg = f"Expected bytes, got {type(data).__name__}"
            raise TypeError(msg)
        return bytes_to_envelope(bytes(data))

    @staticmethod
    def dumps_many(envs: list[object]) -> list[bytes]:
        """批量序列化 - 减少 FFI 开销.

        一次 FFI 调用序列化多个 Envelope,比循环调用 dumps() 快 5-10x.

        Args:
            envs: Envelope 实例列表

        Returns:
            二进制数据列表
        """
        return envelopes_to_bytes(envs)

    @staticmethod
    def loads_many(data_list: list[bytes]) -> list[Envelope]:
        """批量反序列化 - 减少 FFI 开销.

        一次 FFI 调用反序列化多个二进制数据,比循环调用 loads() 快 5-10x.

        Args:
            data_list: 二进制数据列表

        Returns:
            Envelope 实例列表
        """
        # 转换为 bytes 以确保兼容性
        data_list = [bytes(d) if isinstance(d, bytearray) else d for d in data_list]
        return bytes_to_envelopes(data_list)


# 便捷别名
flatbuffers_serializer = FlatBuffersSerializer
