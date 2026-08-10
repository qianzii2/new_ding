# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Send 能力: text/image/file/ding/card 五个基础发送 Intent."""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from ._base import Intent


class SendTextIntent(Intent, frozen=True, kw_only=True):
    """发送文本消息意图 (类型安全)."""

    kind: Literal["send_text"] = "send_text"  # type: ignore[assignment]
    text: str = ""
    at: list[str] | None = None
    is_at_all: bool = False


class SendImageIntent(Intent, frozen=True, kw_only=True):
    """发送图片消息意图 (类型安全)."""

    kind: Literal["send_image"] = "send_image"  # type: ignore[assignment]
    path_or_url: str = ""


class SendFileIntent(Intent, frozen=True, kw_only=True):
    """发送文件消息意图 (类型安全)."""

    kind: Literal["send_file"] = "send_file"  # type: ignore[assignment]
    path: str = ""


class SendDingIntent(Intent, frozen=True, kw_only=True):
    """发送 Ding 强提醒意图.

    钉钉 Ding 是强提醒，会持续通知直到用户点击查看。
    用于紧急订单、值班换班等必须送达的场景。
    """

    kind: Literal["send_ding"] = "send_ding"  # type: ignore[assignment]
    receivers: list[str] = []  # 用户 staff_id 列表
    content: str = ""
    remind_type: int = 1  # 1: 管理员指定, 2: 所有人
    call_voice: bool = False  # 是否语音提醒


class SendCardIntent(Intent, frozen=True, kw_only=True):
    """发送交互卡片意图.

    钉钉卡片支持按钮点击回调，可用于订单确认、换班审批等场景。
    """

    kind: Literal["send_card"] = "send_card"  # type: ignore[assignment]
    template_id: str = ""  # 卡片模板 ID
    card_data: dict[str, Any] = msgspec.field(default_factory=dict)  # 卡片数据
    callback_type: str = "STREAM"  # "STREAM" | "HTTP"
    callback_route_key: str = ""  # 回调路由 key
    at_sender: bool = False  # 是否 @ 发件人
    at_all: bool = False  # 是否 @ 所有人
    support_forward: bool = True  # 是否支持转发


__all__ = [
    "SendCardIntent",
    "SendDingIntent",
    "SendFileIntent",
    "SendImageIntent",
    "SendTextIntent",
]