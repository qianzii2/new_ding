# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Card 高级能力: 流式更新 / 注册回调 / 创建并发送 / 模板列表与查询."""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from ._base import Intent


class StreamingUpdateCardIntent(Intent, frozen=True, kw_only=True):
    """流式更新卡片意图."""

    kind: Literal["streaming_update_card"] = "streaming_update_card"  # type: ignore[assignment]
    out_track_id: str = ""
    content: str = ""
    guid: str = ""
    key: str = ""
    is_full: bool = False
    is_finalize: bool = False
    is_error: bool = False


class RegisterCardCallbackIntent(Intent, frozen=True, kw_only=True):
    """注册卡片回调意图."""

    kind: Literal["register_card_callback"] = "register_card_callback"  # type: ignore[assignment]
    callback_url: str = ""
    callback_route_key: str = ""
    api_secret: str = ""
    force_update: bool = False


class CreateAndDeliverCardIntent(Intent, frozen=True, kw_only=True):
    """创建并发送卡片意图."""

    kind: Literal["create_and_deliver_card"] = "create_and_deliver_card"  # type: ignore[assignment]
    card_template_id: str = ""
    card_data: dict[str, Any] = msgspec.field(default_factory=dict)
    user_id: str = ""
    out_track_id: str = ""
    open_space_id: str = ""
    callback_route_key: str = ""
    callback_type: str = "STREAM"
    im_robot_open_space_model: dict[str, Any] = msgspec.field(default_factory=dict)
    im_group_open_space_model: dict[str, Any] = msgspec.field(default_factory=dict)


class ListCardTemplatesIntent(Intent, frozen=True, kw_only=True):
    """列出卡片模板意图."""

    kind: Literal["list_card_templates"] = "list_card_templates"  # type: ignore[assignment]
    template_ids: list[str] = msgspec.field(default_factory=list)


class GetCardTemplateIntent(Intent, frozen=True, kw_only=True):
    """查询卡片模板意图."""

    kind: Literal["get_card_template"] = "get_card_template"  # type: ignore[assignment]
    template_id: str = ""


__all__ = [
    "CreateAndDeliverCardIntent",
    "GetCardTemplateIntent",
    "ListCardTemplatesIntent",
    "RegisterCardCallbackIntent",
    "StreamingUpdateCardIntent",
]