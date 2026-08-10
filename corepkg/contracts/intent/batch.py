# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Batch 能力: 批量发送与批量撤回 Intent."""

from __future__ import annotations

from typing import Literal

from ._base import Intent


class BatchSendOTOIntent(Intent, frozen=True, kw_only=True):
    """批量发送单聊消息意图 (1对多)."""

    kind: Literal["batch_send_oto"] = "batch_send_oto"  # type: ignore[assignment]
    user_ids: list[str] = []
    msg_key: str = ""
    msg_param: str = ""


class BatchRecallGroupIntent(Intent, frozen=True, kw_only=True):
    """批量撤回群消息意图."""

    kind: Literal["batch_recall_group"] = "batch_recall_group"  # type: ignore[assignment]
    open_conversation_id: str = ""
    process_query_keys: list[str] = []
    chatbot_id: str = ""


class BatchRecallOTOIntent(Intent, frozen=True, kw_only=True):
    """批量撤回单聊消息意图."""

    kind: Literal["batch_recall_oto"] = "batch_recall_oto"  # type: ignore[assignment]
    process_query_keys: list[str] = []


__all__ = ["BatchRecallGroupIntent", "BatchRecallOTOIntent", "BatchSendOTOIntent"]