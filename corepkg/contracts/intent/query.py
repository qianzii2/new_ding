# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Query 能力: 已读状态查询 Intent."""

from __future__ import annotations

from typing import Literal

from ._base import Intent


class QueryReadStatusIntent(Intent, frozen=True, kw_only=True):
    """查询消息已读状态意图.

    用于需要确认消息送达的场景，如值班通知、紧急广播等。
    """

    kind: Literal["query_read_status"] = "query_read_status"  # type: ignore[assignment]
    process_query_key: str = ""


class QueryDingReadStatusIntent(Intent, frozen=True, kw_only=True):
    """查询 Ding 已读状态意图."""

    kind: Literal["query_ding_read_status"] = "query_ding_read_status"  # type: ignore[assignment]
    open_ding_id: str = ""


__all__ = ["QueryDingReadStatusIntent", "QueryReadStatusIntent"]