# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_recall.py - Recall/Batch Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

from typing import Any

from alibabacloud_dingtalk.robot_1_0.models import (
    BatchRecallGroupHeaders,
    BatchRecallGroupRequest,
    BatchRecallOTOHeaders,
    BatchRecallOTORequest,
    BatchSendOTOHeaders,
    BatchSendOTORequest,
)
from alibabacloud_dingtalk.robot_1_0.models import (
    PrivateChatQueryHeaders,
    PrivateChatQueryRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _RecallCapabilityMixin:
    """recall_message / query_private_chat 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any
    _enable_recall: bool
    _private_chat_enabled: bool
    _default_window: str

    async def recall_message(
        self,
        message_id: str,
        *,
        msg_type: str = "sampleText",
        window: str | None = None,
    ) -> bool:
        """撤回消息 (群聊/私聊).

        Args:
            message_id: 待撤回的消息 ID.
            msg_type: 消息类型 (sampleText/sampleImageMsg/sampleFile 等).
            window: 目标窗口.

        Returns:
            bool: 撤回是否成功.
        """
        if not self._enable_recall:
            logger.debug("bot=%s 撤回功能未启用", self.name)
            return False
        try:
            resolved = self._resolve_window(window) if window else self._default_window
            channel, conv_id, fb_ch, fb_id = self._parse_window(resolved)

            # session 通道降级到 fallback
            if channel == "session":
                conv_id = fb_id or conv_id
                channel = fb_ch or channel

            if channel == "org_group":
                return self._org_group_recall(message_id, conv_id)
            elif channel == "private":
                if not self._private_chat_enabled:
                    logger.warning("bot=%s 私聊功能未启用", self.name)
                    return False
                return self._private_chat_recall(message_id, conv_id)
            elif channel == "webhook":
                if conv_id not in self._windows:
                    logger.warning("bot=%s 无法撤回: 群 %r 无 SDK 通道", self.name, conv_id)
                    return False
                return self._org_group_recall(message_id, self._windows[conv_id])
            else:
                logger.warning("bot=%s 未知通道类型 %r", self.name, channel)
                return False
        except Exception as exc:
            logger.warning(
                "recall_message 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return False

    async def query_private_chat(
        self,
        open_conversation_id: str,
        *,
        cursor: int = 0,
        size: int = 20,
    ) -> dict[str, Any] | None:
        """查询私聊消息历史.

        Args:
            open_conversation_id: 私聊会话 ID.
            cursor: 分页游标.
            size: 每页大小.

        Returns:
            dict | None: 消息列表或 None (失败时).
        """
        try:
            headers = PrivateChatQueryHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = PrivateChatQueryRequest(
                open_conversation_id=open_conversation_id,
                next_token=str(cursor) if cursor else "",
                max_results=size,
                robot_code=self._robot_code,
            )

            resp = self._robot_client.private_chat_query_with_options(
                req,
                headers,
                util_models.RuntimeOptions(),
            )

            if resp.body:
                return {
                    "has_more": resp.body.has_more or False,
                    "next_cursor": resp.body.next_cursor or 0,
                    "messages": resp.body.list or [],
                }
            return None
        except Exception as exc:
            logger.warning(
                "query_private_chat 失败 | bot=%s | %s: %s",
                self.name,
                type(exc).__name__,
                exc,
            )
            return None


class _BatchCapabilityMixin:
    """batch_send_oto / batch_recall_group / batch_recall_oto 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any
    _enable_recall: bool

    async def batch_send_oto(
        self,
        user_ids: list[str],
        msg_key: str,
        msg_param: str,
    ) -> bool:
        """批量发送单聊消息 (1对多).

        Args:
            user_ids: 接收者 user_id 列表.
            msg_key: 消息模板标识.
            msg_param: 消息模板参数 (JSON 字符串).

        Returns:
            bool: 发送是否成功.
        """
        try:
            headers = BatchSendOTOHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = BatchSendOTORequest(
                robot_code=self._robot_code,
                user_ids=user_ids,
                msg_key=msg_key,
                msg_param=msg_param,
            )
            self._robot_client.batch_send_otowith_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "batch_send_oto 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def batch_recall_group(
        self,
        open_conversation_id: str,
        process_query_keys: list[str],
        chatbot_id: str = "",
    ) -> bool:
        """批量撤回群消息.

        Args:
            open_conversation_id: 群会话 ID.
            process_query_keys: 待撤回消息 ID 列表.
            chatbot_id: 机器人实例 ID (可选).

        Returns:
            bool: 撤回是否成功.
        """
        if not self._enable_recall:
            return False
        try:
            headers = BatchRecallGroupHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = BatchRecallGroupRequest(
                open_conversation_id=open_conversation_id,
                process_query_keys=process_query_keys,
                chatbot_id=chatbot_id,
            )
            self._robot_client.batch_recall_group_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "batch_recall_group 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def batch_recall_oto(
        self,
        process_query_keys: list[str],
    ) -> bool:
        """批量撤回单聊消息.

        Args:
            process_query_keys: 待撤回消息 ID 列表.

        Returns:
            bool: 撤回是否成功.
        """
        if not self._enable_recall:
            return False
        try:
            headers = BatchRecallOTOHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = BatchRecallOTORequest(
                robot_code=self._robot_code,
                process_query_keys=process_query_keys,
            )
            self._robot_client.batch_recall_otowith_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "batch_recall_oto 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False


__all__ = ["_RecallCapabilityMixin", "_BatchCapabilityMixin"]
