# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_group.py - Group Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

from typing import Any

from alibabacloud_dingtalk.robot_1_0.models import (
    AddOrgRobotInstanceToGroupHeaders,
    AddOrgRobotInstanceToGroupRequest,
    GetBotListInGroupHeaders,
    GetBotListInGroupRequest,
    ManageSingleChatRobotStatusHeaders,
    ManageSingleChatRobotStatusRequest,
    QueryBotInstanceInGroupInfoHeaders,
    QueryBotInstanceInGroupInfoRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _GroupCapabilityMixin:
    """add_robot_to_group / get_bot_list_in_group / query_bot_instance_in_group /
    manage_single_chat_status 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any

    async def add_robot_to_group(
        self,
        open_conversation_id: str,
    ) -> bool:
        """添加机器人到群.

        Args:
            open_conversation_id: 群会话 ID.

        Returns:
            bool: 添加是否成功.
        """
        try:
            headers = AddOrgRobotInstanceToGroupHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = AddOrgRobotInstanceToGroupRequest(
                open_conversation_id=open_conversation_id,
                robot_code=self._robot_code,
            )
            self._robot_client.add_org_robot_instance_to_group_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "add_robot_to_group 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def get_bot_list_in_group(
        self,
        open_conversation_id: str,
    ) -> list[dict[str, Any]] | None:
        """查询群中机器人列表.

        Args:
            open_conversation_id: 群会话 ID.

        Returns:
            list[dict] | None: 机器人列表或 None (失败时).
        """
        try:
            headers = GetBotListInGroupHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = GetBotListInGroupRequest(
                open_conversation_id=open_conversation_id,
            )
            resp = self._robot_client.get_bot_list_in_group_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            if resp.body:
                return getattr(resp.body, "bot_list", None) or []
            return None
        except Exception as exc:
            logger.warning(
                "get_bot_list_in_group 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None

    async def query_bot_instance_in_group(
        self,
        *,
        page_number: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any] | None:
        """查询机器人所在群的信息.

        Args:
            page_number: 页码.
            page_size: 每页大小.

        Returns:
            dict | None: 分页结果或 None (失败时).
        """
        try:
            headers = QueryBotInstanceInGroupInfoHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = QueryBotInstanceInGroupInfoRequest(
                robot_code=self._robot_code,
                page_number=page_number,
                page_size=page_size,
            )
            resp = self._robot_client.query_bot_instance_in_group_info_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            if resp.body:
                return {
                    "list": getattr(resp.body, "list", None) or [],
                    "has_more": getattr(resp.body, "has_more", False),
                }
            return None
        except Exception as exc:
            logger.warning(
                "query_bot_instance_in_group 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None

    async def manage_single_chat_status(
        self,
        status: str,
    ) -> bool:
        """管理单聊机器人状态.

        Args:
            status: 状态 ("ENABLE"/"DISABLE").

        Returns:
            bool: 设置是否成功.
        """
        try:
            headers = ManageSingleChatRobotStatusHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = ManageSingleChatRobotStatusRequest(
                robot_code=self._robot_code,
                status=status,
            )
            self._robot_client.manage_single_chat_robot_status_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "manage_single_chat_status 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False


__all__ = ["_GroupCapabilityMixin"]
