# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore 适配层 - envelope 模块

当 corecore Rust 扩展可用时，使用 Rust 后端加速；
否则回退到纯 Python 实现。

注意：
- Rust 导出的类名带有 Py 前缀（如 PyEnvelope），Python 适配层会去掉前缀
- Rust 版本 Envelope 提供高性能的 JSON 序列化/反序列化
- Rust 版本使用真正的 UUID v4 作为信封 ID，而非时间戳拼接
- Rust Envelope.to_dict() 返回的 dict 结构与 Python msgspec 版本不完全一致，
  适配层负责抹平差异（详见各方法 docstring）

Usage:
    from corepkg.contracts.envelope_corecore import Envelope, from_dict, RUST_AVAILABLE

FlatBuffers 序列化:
    from corepkg.contracts.envelope_corecore import flatbuffers_serializer
    data = flatbuffers_serializer.dumps(envelope)
    env = flatbuffers_serializer.loads(data)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import PyEnvelope as _RustEnvelope
    _RUST_AVAILABLE = True
except ImportError:
    pass

# FlatBuffers 支持
_FB_AVAILABLE = False
if _RUST_AVAILABLE:
    try:
        from corecore import envelope_to_bytes, bytes_to_envelope
        _FB_AVAILABLE = True
    except ImportError:
        pass

if TYPE_CHECKING:
    pass


# 如果 Rust 可用，使用 Rust 版本
if _RUST_AVAILABLE:
    Envelope = _RustEnvelope  # type: ignore

    def from_dict(data: dict[str, Any]) -> _RustEnvelope:
        """从字典创建 Envelope.

        支持的字段（与 Python msgspec 版本对齐）：
        - id, type, msg_kind, text
        - source: {kind, name}
        - content, raw: {str: str|数值|bool}
        - source_msg_id, conversation_id, sender_id, sender_name
        - reply_to: {kind, name}
        - trace_id, upstream_trace_id, hop_count, received_at, topic

        Returns:
            Envelope 实例
        """
        return _RustEnvelope.from_dict(data)

else:
    # Python 回退：使用原始的 msgspec Struct
    from .envelope import Envelope as _PythonEnvelope

    Envelope = _PythonEnvelope  # type: ignore

    def from_dict(data: dict[str, Any]) -> _PythonEnvelope:
        """从字典创建 Envelope."""
        return _PythonEnvelope(**data)


__all__ = [
    "Envelope",
    "from_dict",
    "RUST_AVAILABLE",
    "FB_AVAILABLE",
    "FlatBuffersSerializer",
]

RUST_AVAILABLE = _RUST_AVAILABLE
FB_AVAILABLE = _FB_AVAILABLE


class FlatBuffersSerializer:
    """FlatBuffers 二进制序列化器.

    提供比 JSON 更高性能的序列化/反序列化。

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
        return _FB_AVAILABLE

    @staticmethod
    def dumps(env: Envelope) -> bytes:
        """将 Envelope 序列化为 FlatBuffers 二进制.

        Args:
            env: Envelope 实例

        Returns:
            二进制数据

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not _FB_AVAILABLE:
            raise RuntimeError(
                "FlatBuffers 不可用。请确保 corecore 已编译且启用了 flatbuffers feature。"
            )
        return envelope_to_bytes(env)

    @staticmethod
    def loads(data: bytes) -> Envelope:
        """从 FlatBuffers 二进制反序列化为 Envelope.

        Args:
            data: 二进制数据

        Returns:
            Envelope 实例

        Raises:
            RuntimeError: FlatBuffers 不可用时
        """
        if not _FB_AVAILABLE:
            raise RuntimeError(
                "FlatBuffers 不可用。请确保 corecore 已编译且启用了 flatbuffers feature。"
            )
        return bytes_to_envelope(data)


# 便捷别名
flatbuffers_serializer = FlatBuffersSerializer
