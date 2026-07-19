"""features 模块共享工具。

各 feature 的 handler 可直接从此模块导入通用工具,避免重复代码。

导入规范:
    from features.shared import (
        sender,       # 从 Envelope 获取发送者
        text,         # 获取消息文本
        parse_args,   # 解析参数
        # 常用类型 (避免每个 handler 重复 import)
        Envelope,
        Target,
        SendText,
        RegexRule,
        handler,
    )
"""

from __future__ import annotations

from corepkg.contracts.envelope import Envelope, Target
from corepkg.contracts.intent import SendText
from corepkg.contracts.rule import RegexRule
from corepkg.runtime.handler import handler


def sender(env: Envelope, default: str = "同学") -> str:
    """返回发送人字符串(sender_name 或默认值)。"""
    return env.sender_name or default


def text(env: Envelope) -> str:
    """返回 envelope.text(去除首尾空白)。"""
    return (env.text or "").strip()


def parse_args(env: Envelope) -> list[str]:
    """返回 text() 按空白分割的列表。"""
    return text(env).split()


# 向后兼容别名（已废弃，仅用于迁移）
# extract_sender = sender  # 已废弃，使用 sender 即可


__all__ = [
    # 工具函数
    "sender",
    "text",
    "parse_args",
    # 常用类型 (方便 handler 直接从此导入)
    "Envelope",
    "Target",
    "SendText",
    "RegexRule",
    "handler",
]
