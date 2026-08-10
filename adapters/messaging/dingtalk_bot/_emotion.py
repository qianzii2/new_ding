# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_emotion.py - Emotion Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

from typing import Any

from alibabacloud_dingtalk.robot_1_0.models import (
    RobotRecallEmotionHeaders,
    RobotRecallEmotionRequest,
    RobotReplyEmotionHeaders,
    RobotReplyEmotionRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _EmotionCapabilityMixin:
    """reply_emotion / recall_emotion 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any

    async def reply_emotion(
        self,
        open_msg_id: str,
        open_conversation_id: str,
        emotion_type: str,
        emotion_name: str = "",
        text_emotion: dict[str, Any] | None = None,
    ) -> bool:
        """回复表情.

        Args:
            open_msg_id: 被回复的消息 ID.
            open_conversation_id: 会话 ID.
            emotion_type: 表情类型 (emoji/symbol/text).
            emotion_name: 表情名称 (emoji/symbol 时使用).
            text_emotion: 文字表情参数 (text 时使用).

        Returns:
            bool: 发送是否成功.
        """
        try:
            headers = RobotReplyEmotionHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = RobotReplyEmotionRequest(
                robot_code=self._robot_code,
                open_msg_id=open_msg_id,
                open_conversation_id=open_conversation_id,
                emotion_type=emotion_type,
                emotion_name=emotion_name,
                text_emotion=text_emotion,
            )
            self._robot_client.robot_reply_emotion_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "reply_emotion 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def recall_emotion(
        self,
        open_msg_id: str,
        open_conversation_id: str,
        emotion_type: str,
        emotion_name: str = "",
        text_emotion: dict[str, Any] | None = None,
    ) -> bool:
        """撤回表情回复.

        Args:
            open_msg_id: 表情消息 ID.
            open_conversation_id: 会话 ID.
            emotion_type: 表情类型 (emoji/symbol/text).
            emotion_name: 表情名称 (emoji/symbol 时使用).
            text_emotion: 文字表情参数 (text 时使用).

        Returns:
            bool: 撤回是否成功.
        """
        try:
            headers = RobotRecallEmotionHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = RobotRecallEmotionRequest(
                robot_code=self._robot_code,
                open_msg_id=open_msg_id,
                open_conversation_id=open_conversation_id,
                emotion_type=emotion_type,
                emotion_name=emotion_name,
                text_emotion=text_emotion,
            )
            self._robot_client.robot_recall_emotion_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "recall_emotion 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False


__all__ = ["_EmotionCapabilityMixin"]
