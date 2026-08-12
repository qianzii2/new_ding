# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Corecore 适配层 - envelope 模块.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将直接失败 (ImportError) ——
"无 Python fallback" 承诺由导入期抛错来强制, 避免下游 ``isinstance(env, Envelope)``
在 Envelope=None 时悄悄 TypeError.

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

from corecore import (
    Envelope as _RustEnvelope,
)
from corecore import (
    bytes_to_envelope,
    bytes_to_envelopes,
    envelope_to_bytes,
    envelopes_to_bytes,
)

# 类型别名: 直接绑定 Rust 类, 没有 fallback. 之前 ``Envelope = _RustEnvelope if ... else None``
# 在 corecore 未编译时把 Envelope 设成 None, 任何 ``isinstance(env, Envelope)`` 都会
# TypeError 而不是更直观的 ImportError. 现在导入期就失败, 行为更可预测.
Envelope = _RustEnvelope

# 历史: 早期实现有一个 ``FB_AVAILABLE = True`` 硬编码变量, 被多处
# ``if FB_AVAILABLE`` 误用; 但 Rust 端 FlatBuffers feature 未启用时
# ``envelope_to_bytes`` 仍抛 RuntimeError, 硬编码 True 造成"看着可用
# 实际不可用" 的隐性分裂. 修复后:
# 1. 删除此变量 (无任何生产代码再读它, serialization.py 改走
#    ``FlatBuffersSerializer.available()`` 真实探测);
# 2. 删 ``__all__`` 中的 "FB_AVAILABLE" 条目, 防止后续误 re-export.
# 注: 曾经 ``from corepkg.contracts.envelope_corecore import FB_AVAILABLE``
# 路径被删, 任何还想用这个变量的代码应改走 ``FlatBuffersSerializer.available()``,
# 行为在 feature 未启用时返回 False, 不会被硬编码 True 误导.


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
    "Envelope",
    "FlatBuffersSerializer",
    "from_dict",
    "flatbuffers_serializer",
]

# 注意: ``flatbuffers_serializer`` 是模块底部 ``FlatBuffersSerializer`` 的 alias
# (第 181 行 ``flatbuffers_serializer = FlatBuffersSerializer``), 加载时 ``__all__``
# 字符串列表本身不强制顺序. 但 ``from X import flatbuffers_serializer`` 会触发
# ``getattr``, 所以 *模块顶层作用域内 ``flatbuffers_serializer`` 必须存在* —— 这是
# 文件底部别名生效的条件. 不要在文件中间再 import 一个同名 ``flatbuffers_serializer``
# (e.g. ``from .foo import flatbuffers_serializer``) 覆盖底部别名, 会让:
#   1. ``__all__`` 顶部声明看似 OK, 实际 import 时拿到的是另一个对象;
#   2. ``corepkg.serialization`` 的 ``FlatBuffersSerializer`` 引用全链路污染.
# 历史包袱: 早期实现曾有模块中部 ``flatbuffers_serializer = ...`` 一行被删, 留下
# 底部 alias. 不要"再合并到顶部"—— 与现有 from-attribute 行为偏离, 是 *有意* 的.


class FlatBuffersSerializer:
    """FlatBuffers 二进制序列化器.

    提供比 JSON 更高性能的序列化/反序列化.

    Attributes:
        available: FlatBuffers 是否可用 (恒为 True, 因本模块强制 corecore).

    Example:
        from corepkg.contracts.envelope_corecore import FlatBuffersSerializer, Envelope

        serializer = FlatBuffersSerializer()
        data = serializer.dumps(envelope)
        env = serializer.loads(data)
    """

    @staticmethod
    def available() -> bool:
        """FlatBuffers 是否可用.

        真实探测: 调用 ``envelope_to_bytes`` 一次, 不抛错才返回 True.
        ``envelope_corecore.FB_AVAILABLE`` 是历史包袱 (硬编码 True), 但
        Rust 端 feature 未启用时 ``envelope_to_bytes`` 抛 ``RuntimeError``,
        所以这里用 try/except 真实探测.
        """
        try:
            # 构造一个最简 envelope 探测
            env = Envelope()
            envelope_to_bytes(env)
            return True
        except RuntimeError:
            return False
        except Exception:
            return False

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
