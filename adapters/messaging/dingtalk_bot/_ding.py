# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_ding.py - Ding Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

import time
from typing import Any

from alibabacloud_dingtalk.robot_1_0.models import (
    RobotRecallDingHeaders,
    RobotRecallDingRequest,
    RobotSendDingHeaders,
    RobotSendDingRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _DingCapabilityMixin:
    """send_ding / recall_ding / send_ding_message / query_ding_read_status 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any
    _ding_rate_limit: int
    _ding_sent_count: int
    _ding_window_start: float

    async def send_ding(
        self,
        receivers: list[str],
        content: str,
        *,
        remind_type: int = 1,
        call_voice: bool = False,
    ) -> str | None:
        """发送 Ding 强提醒.

        Args:
            receivers: 用户 staff_id 列表.
            content: 提醒内容.
            remind_type: 提醒类型 (1=管理员指定, 2=所有人).
            call_voice: 是否语音提醒.

        Returns:
            str | None: ding_id 或 None.
        """
        # Ding 频率限制
        current_time = time.time()
        window_duration = 60.0  # 1 分钟窗口

        # 重置窗口计数
        if current_time - self._ding_window_start >= window_duration:
            self._ding_sent_count = 0
            self._ding_window_start = current_time

        # 检查是否超限
        if self._ding_sent_count >= self._ding_rate_limit:
            logger.warning(
                "Ding 发送频率超限 | bot=%s | limit=%d | "
                "sent=%d | 等待 %d 秒",
                self.name,
                self._ding_rate_limit,
                self._ding_sent_count,
                int(window_duration - (current_time - self._ding_window_start)),
            )
            return None

        try:
            headers = RobotSendDingHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token

            req = RobotSendDingRequest(
                receiver_user_id_list=receivers,
                content=content,
                remind_type=remind_type,
                call_voice=call_voice,
                robot_code=self._robot_code,
            )

            resp = self._robot_client.robot_send_ding_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )

            if resp.body and resp.body.ding_send_result_id:
                self._ding_sent_count += 1
                return resp.body.ding_send_result_id
            return None
        except Exception as exc:
            logger.warning(
                "send_ding 失败 | bot=%s | receivers=%s | %s: %s",
                self.name,
                receivers,
                type(exc).__name__,
                exc,
            )
            return None

    async def recall_ding(self, ding_id: str) -> bool:
        """撤回发出的钉提醒.

        Args:
            ding_id: 钉提醒 ID (send_ding 返回的 ding_id).

        Returns:
            bool: 撤回是否成功.
        """
        try:
            headers = RobotRecallDingHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = RobotRecallDingRequest(
                open_ding_id=ding_id,
                robot_code=self._robot_code,
            )

            self._robot_client.robot_recall_ding_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "recall_ding 失败 | bot=%s | ding_id=%s | %s: %s",
                self.name,
                ding_id,
                type(exc).__name__,
                exc,
            )
            return False

    async def send_ding_message(
        self,
        ding_template_id: str,
        receiver_user_id_list: list[str],
        *,
        open_conversation_id: str = "",
        content_params: dict[str, Any] | None = None,
    ) -> bool:
        """发送 Ding 关联的群消息.

        Args:
            ding_template_id: Ding 模板 ID.
            receiver_user_id_list: 接收者 user_id 列表.
            open_conversation_id: 群会话 ID.
            content_params: Ding 模板参数.

        Returns:
            bool: 发送是否成功.
        """
        from alibabacloud_dingtalk.robot_1_0.models import (
            SendRobotDingMessageHeaders,
            SendRobotDingMessageRequest,
        )

        try:
            headers = SendRobotDingMessageHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = SendRobotDingMessageRequest(
                robot_code=self._robot_code,
                ding_template_id=ding_template_id,
                receiver_user_id_list=receiver_user_id_list,
                open_conversation_id=open_conversation_id,
                content_params=content_params,
            )
            self._robot_client.send_robot_ding_message_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "send_ding_message 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def query_ding_read_status(
        self,
        open_ding_id: str,
    ) -> dict[str, Any] | None:
        """查询 Ding 已读状态.

        Args:
            open_ding_id: Ding ID.

        Returns:
            dict | None: 已读状态或 None (失败时).
        """
        from alibabacloud_dingtalk.robot_1_0.models import (
            QueryRobotDingReadStatusHeaders,
            QueryRobotDingReadStatusRequest,
        )

        try:
            headers = QueryRobotDingReadStatusHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = QueryRobotDingReadStatusRequest(
                robot_code=self._robot_code,
                open_ding_id=open_ding_id,
            )
            resp = self._robot_client.query_robot_ding_read_status_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            if resp.body:
                return {
                    "read_count": getattr(resp.body, "read_count", 0),
                    "unread_count": getattr(resp.body, "unread_count", 0),
                    "read_user_ids": getattr(resp.body, "read_user_id_list", None) or [],
                }
            return None
        except Exception as exc:
            logger.warning(
                "query_ding_read_status 失败 | bot=%s | ding=%s | %s: %s",
                self.name, open_ding_id, type(exc).__name__, exc,
            )
            return None


__all__ = ["_DingCapabilityMixin"]
