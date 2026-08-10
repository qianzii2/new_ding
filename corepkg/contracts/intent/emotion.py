# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Emotion 能力: 表情互动 Intent."""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from ._base import Intent


class ReplyEmotionIntent(Intent, frozen=True, kw_only=True):
    """回复表情意图."""

    kind: Literal["reply_emotion"] = "reply_emotion"  # type: ignore[assignment]
    open_msg_id: str = ""
    open_conversation_id: str = ""
    emotion_type: str = ""
    emotion_name: str = ""
    text_emotion: dict[str, Any] = msgspec.field(default_factory=dict)


class RecallEmotionIntent(Intent, frozen=True, kw_only=True):
    """撤回表情回复意图."""

    kind: Literal["recall_emotion"] = "recall_emotion"  # type: ignore[assignment]
    open_msg_id: str = ""
    open_conversation_id: str = ""
    emotion_type: str = ""
    emotion_name: str = ""
    text_emotion: dict[str, Any] = msgspec.field(default_factory=dict)


__all__ = ["RecallEmotionIntent", "ReplyEmotionIntent"]