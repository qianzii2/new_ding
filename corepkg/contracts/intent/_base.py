# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 基类与 IntentKind 联合.

本模块只承载 ``Intent`` 基类与 ``IntentKind`` 字面量联合.
``AnyIntent`` 联合在 ``intent/__init__.py`` 用 TYPE_CHECKING 块拼装,
避免子模块互相反向 import 形成循环.
"""

from __future__ import annotations

from typing import Literal

import msgspec

from .. import envelope as _envelope

Target = _envelope.Target

IntentKind = Literal[
    "send_text",
    "send_image",
    "send_file",
    "audit_log",
    # "remember" — 已在 v0.9 移除, 从未产生副作用 (仅计 succeeded=1), 属误导性 API
    "raise_command",
    "send_ding",
    "send_card",
    "query_read_status",
    "recall_message",
    "update_card",
    "close_card",
    "download_file",
    "recall_ding",
    "batch_send_oto",
    "batch_recall_group",
    "batch_recall_oto",
    "reply_emotion",
    "recall_emotion",
    "execute_ai_skill",
    "set_robot_plugin",
    "query_robot_plugin",
    "clear_robot_plugin",
    "add_robot_to_group",
    "get_bot_list_in_group",
    "query_bot_instance_in_group",
    "manage_single_chat_status",
    "send_ding_message",
    "query_ding_read_status",
    "streaming_update_card",
    "register_card_callback",
    "create_and_deliver_card",
    "list_card_templates",
    "get_card_template",
]


class Intent(msgspec.Struct, frozen=True, kw_only=True):
    """声明式的"用户意图" - 由 App 层统一 fan-out 到 peer.

    Attributes:
        kind: intent 类型.
        target: 涉及发送时的目标; None 表示非发送类 (审计/记忆/命令).
        trace_id: 透传 trace_id.
        env_id: envelope.id 透传, 供幂等去重.

    子类 (send_*): 使用具体字段, 类型安全.
    子类 (audit_log/raise_command): 使用 payload dict, 字段在 TypedDict 中定义.
    """

    kind: IntentKind
    target: Target | None = None
    trace_id: str = ""
    env_id: str = ""


__all__ = ["Intent", "IntentKind", "Target"]