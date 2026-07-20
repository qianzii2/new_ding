# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""统一 ID 生成工具.

所有 envelope.id, trace_id 等短 ID 生成统一使用此模块.

ID 策略:
- envelope.id: 12 位十六进制 (48 位熵), 用于消息追踪和幂等去重
- trace_id: 12 位十六进制 (48 位熵), 用于全链路追踪

为什么不用完整 UUID?
- 12 位 hex = 48 位熵, 对消息追踪场景足够
- 更短, 便于日志阅读和调试
- 若未来需要更高可靠性, 可扩展为完整 UUID
"""

from __future__ import annotations

import uuid

# ID 长度常量
ENVELOPE_ID_LENGTH = 12
TRACE_ID_LENGTH = 12


def new_envelope_id() -> str:
    """生成信封唯一 ID.

    使用 uuid.uuid4 的前 12 位十六进制字符 (48 位熵).
    对消息追踪和幂等去重场景足够.

    Returns:
        str: 12 位十六进制字符串.
    """
    return uuid.uuid4().hex[:ENVELOPE_ID_LENGTH]


def new_trace_id() -> str:
    """生成追踪 ID.

    使用 uuid.uuid4 的前 12 位十六进制字符 (48 位熵).
    用于全链路追踪标识.

    Returns:
        str: 12 位十六进制字符串.
    """
    return uuid.uuid4().hex[:TRACE_ID_LENGTH]


__all__ = [
    "ENVELOPE_ID_LENGTH",
    "TRACE_ID_LENGTH",
    "new_envelope_id",
    "new_trace_id",
]
