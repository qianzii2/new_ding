# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_query.py - Query Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from alibabacloud_dingtalk.robot_1_0.models import OrgGroupQueryHeaders, OrgGroupQueryRequest
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

if TYPE_CHECKING:
    from corepkg.contracts.intent import ReadStatusResult

logger = get_logger(__name__)


class _QueryCapabilityMixin:
    """query_read_status 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any
    _windows: dict[str, str]
    _default_window: str

    async def query_read_status(
        self,
        process_query_key: str,
        *,
        window: str | None = None,
    ) -> "ReadStatusResult | None":
        """查询消息已读状态.

        Args:
            process_query_key: 发送消息时返回的 process_query_key.
            window: 目标窗口.

        Returns:
            ReadStatusResult | None: 查询结果.
        """
        try:
            resolved = self._resolve_window(window) if window else self._default_window
            channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)

            # session 通道降级到 fallback (已读查询不支持 sessionWebhook)
            if channel == "session":
                conv_id = fb_id or conv_id
                channel = fb_ch or channel

            # 已读状态查询仅支持群聊; webhook 通道(群名)需查 windows 获取 conversationId
            if channel == "org_group":
                open_conv_id = conv_id
            elif channel == "webhook":
                if conv_id not in self._windows:
                    logger.warning("bot=%s 无法查询已读状态: 群 %r 无 conversationId", self.name, conv_id)
                    return None
                open_conv_id = self._windows[conv_id]
            else:
                logger.warning("bot=%s 私聊不支持已读状态查询", self.name)
                return None

            headers = OrgGroupQueryHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token

            req = OrgGroupQueryRequest(
                process_query_key=process_query_key,
                open_conversation_id=open_conv_id,
                robot_code=self._robot_code,
            )

            resp = self._robot_client.org_group_query_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )

            if resp.body:
                read_list = resp.body.read_user_ids or []
                return ReadStatusResult(
                    send_status=resp.body.send_status or "UNKNOWN",
                    read_count=len(read_list),
                    unread_count=0,  # 需要计算
                    read_user_ids=[u.user_id for u in read_list if hasattr(u, "user_id")],
                )
            return None
        except Exception as exc:
            logger.warning(
                "query_read_status 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return None


__all__ = ["_QueryCapabilityMixin"]
