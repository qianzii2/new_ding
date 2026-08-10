# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Capability 检查工具.

B.2 重构: duck-typed 检查 peer 是否实现指定 Capability,
比 isinstance(peer, DingCapability) 更宽松, 允许非显式继承 Mixin 的类.
"""

from __future__ import annotations

from typing import Any

from corepkg.runtime.ports import (
    AICapability,
    BatchCapability,
    CardCapability,
    DingCapability,
    DownloadCapability,
    EmotionCapability,
    GroupCapability,
    PluginCapability,
    QueryCapability,
    RecallCapability,
)

# 每个 Capability Protocol 的核心方法集合 (至少有一个即可)
_CAPABILITY_METHODS: dict[type, frozenset[str]] = {
    DingCapability: frozenset({"send_ding", "recall_ding"}),
    QueryCapability: frozenset({"query_read_status", "query_ding_read_status"}),
    RecallCapability: frozenset({"recall_message", "query_private_chat"}),
    BatchCapability: frozenset({"batch_send_oto", "batch_recall_group", "batch_recall_oto"}),
    CardCapability: frozenset({
        "send_card",
        "update_card",
        "close_card",
        "streaming_update_card",
        "register_card_callback",
        "create_and_deliver_card",
        "list_card_templates",
        "get_card_template",
    }),
    DownloadCapability: frozenset({"download_file"}),
    AICapability: frozenset({"execute_ai_skill"}),
    PluginCapability: frozenset({"set_robot_plugin", "query_robot_plugin", "clear_robot_plugin"}),
    GroupCapability: frozenset({
        "add_robot_to_group",
        "get_bot_list_in_group",
        "query_bot_instance_in_group",
        "manage_single_chat_status",
        "send_ding_message",
    }),
    EmotionCapability: frozenset({"reply_emotion", "recall_emotion"}),
}


def has_capability(peer: Any, capability: type) -> bool:
    """检查 peer 是否实现指定 Capability.

    duck-typed 检查: 用 ``hasattr`` + Capability protocol method 集合.
    比 ``isinstance(peer, DingCapability)`` 更宽松, 允许非显式继承 Mixin 的类.

    Args:
        peer: Peer 实例 (BotInstance / ErpInstance).
        capability: Capability Protocol 类型 (如 DingCapability).

    Returns:
        bool: peer 是否实现了该 capability 的所有核心方法.
    """
    methods = _CAPABILITY_METHODS.get(capability)
    if methods is None:
        return False
    return all(callable(getattr(peer, m, None)) for m in methods)


__all__ = [
    "has_capability",
    "AICapability",
    "BatchCapability",
    "CardCapability",
    "DingCapability",
    "DownloadCapability",
    "EmotionCapability",
    "GroupCapability",
    "PluginCapability",
    "QueryCapability",
    "RecallCapability",
]
