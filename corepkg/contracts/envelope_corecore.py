# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Corecore 适配层 - envelope 模块.

本模块的 ``Envelope`` (Rust PyEnvelope) 是 *存储/序列化模型*, 与运行时
``corepkg.contracts.envelope.Envelope`` (msgspec.Struct) 是不同类型, schema
已漂移 (content/raw 仅标量、topic 顶层、无 match), 不可互换. 详见该模块顶部说明.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将直接失败 (ImportError) ——
"无 Python fallback" 承诺由导入期抛错来强制, 避免下游 ``isinstance(env, Envelope)``
在 Envelope=None 时悄悄 TypeError.

Rust Envelope 提供:
- 高性能的 JSON 序列化/反序列化
- 真正的 UUID v4 作为信封 ID

Usage:
    from corepkg.contracts.envelope_corecore import Envelope, from_dict

历史注记 (2026-08): 本模块曾提供 FlatBuffers 二进制序列化
(``FlatBuffersSerializer`` / ``flatbuffers_serializer``), 依赖 Rust 端的
``envelope_to_bytes`` / ``bytes_to_envelope`` 等函数与 ``flatbuffers`` feature.
该 feature 从未在生产构建中启用 (默认 ``default = []``), 序列化路径恒为 JSON,
且 schema 与运行时 Envelope 已漂移, 属于"名义存在、实际不可用"的历史包袱,
已随 Rust 端 flatbuffers_serde / envelope.fbs 一并删除. 不要再试图恢复 ——
未来若要持久化运行时 Envelope, 请统一 schema 或用 msgspec 序列化运行时模型.
"""

from __future__ import annotations

from typing import Any

from corecore import Envelope as _RustEnvelope

# 类型别名: 直接绑定 Rust 类, 没有 fallback. 之前 ``Envelope = _RustEnvelope if ... else None``
# 在 corecore 未编译时把 Envelope 设成 None, 任何 ``isinstance(env, Envelope)`` 都会
# TypeError 而不是更直观的 ImportError. 现在导入期就失败, 行为更可预测.
Envelope = _RustEnvelope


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
    "from_dict",
]
