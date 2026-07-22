# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""features 模块共享工具.

各 feature 的 handler 可直接从此模块导入通用工具,避免重复代码.

导入规范:
    from features.shared import (
        sender,       # 从 Envelope 获取发送者
        text,         # 获取消息文本
        parse_args,   # 解析参数
        # 常用类型 (避免每个 handler 重复 import)
        Envelope,
        Target,
        send_text,
        RegexRule,
        handler,
    )
"""

from __future__ import annotations

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler


def sender(env: Envelope, default: str = "同学") -> str:
    """返回发送人字符串(sender_name 或默认值).

    Args:
        env: Envelope.
        default: 默认值.

    Returns:
        str: 发送人字符串.
    """
    return env.sender_name or default


def text(env: Envelope) -> str:
    """返回 envelope.text(去除首尾空白).

    Args:
        env: Envelope.

    Returns:
        str: 去除首尾空白的消息文本.
    """
    return (env.text or "").strip()


def parse_args(env: Envelope) -> list[str]:
    """返回 text() 按空白分割的列表.

    Args:
        env: Envelope.

    Returns:
        list[str]: 按空白分割的参数列表.
    """
    return text(env).split()


__all__ = [
    # 常用类型 (方便 handler 直接从此导入)
    "Envelope",
    "RegexRule",
    "send_text",
    "Target",
    "handler",
    "parse_args",
    # 工具函数
    "sender",
    "text",
]
