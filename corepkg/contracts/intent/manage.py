# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Manage 能力: 消息撤回 / 卡片更新关闭 / 文件下载 / 钉撤回 Intent."""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from ._base import Intent


class RecallMessageIntent(Intent, frozen=True, kw_only=True):
    """撤回消息意图 (群聊/私聊).

    撤回已发送的消息, 需在消息发送后 24 小时内操作。
    """

    kind: Literal["recall_message"] = "recall_message"  # type: ignore[assignment]
    message_id: str = ""
    msg_type: str = "sampleText"
    window: str | None = None


class UpdateCardIntent(Intent, frozen=True, kw_only=True):
    """更新已发送的交互卡片意图.

    用于动态更新卡片内容，如订单状态变更、倒计时等场景。
    """

    kind: Literal["update_card"] = "update_card"  # type: ignore[assignment]
    card_instance_id: str = ""
    card_data: dict[str, Any] = msgspec.field(default_factory=dict)
    callback_route_key: str = ""


class CloseCardIntent(Intent, frozen=True, kw_only=True):
    """关闭用户端卡片意图.

    关闭用户正在查看的卡片，如订单取消、流程终止等场景。
    """

    kind: Literal["close_card"] = "close_card"  # type: ignore[assignment]
    card_instance_id: str = ""
    callback_route_key: str = ""


class DownloadFileIntent(Intent, frozen=True, kw_only=True):
    """下载消息中的文件/图片意图.

    下载用户发送的文件或图片到本地。
    """

    kind: Literal["download_file"] = "download_file"  # type: ignore[assignment]
    message_id: str = ""
    save_path: str | None = None


class RecallDingIntent(Intent, frozen=True, kw_only=True):
    """撤回钉提醒意图.

    撤回已发送的钉提醒，适用于发错人、内容有误等场景。
    """

    kind: Literal["recall_ding"] = "recall_ding"  # type: ignore[assignment]
    ding_id: str = ""


__all__ = [
    "CloseCardIntent",
    "DownloadFileIntent",
    "RecallDingIntent",
    "RecallMessageIntent",
    "UpdateCardIntent",
]