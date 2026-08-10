# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_ai_plugin.py - AI/Plugin Capability Mixin.

B.4 重构: Capability Mixin 拆分.
"""

from __future__ import annotations

from typing import Any

from alibabacloud_dingtalk.robot_1_0.models import (
    ClearRobotPluginHeaders,
    ClearRobotPluginRequest,
    ExecuteRobotAiSkillHeaders,
    ExecuteRobotAiSkillRequest,
    QueryRobotPluginHeaders,
    QueryRobotPluginRequest,
    SetRobotPluginHeaders,
    SetRobotPluginRequest,
)
from alibabacloud_tea_util import models as util_models

from corepkg.runtime.logging import get_logger

logger = get_logger(__name__)


class _AICapabilityMixin:
    """execute_ai_skill 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any

    async def execute_ai_skill(
        self,
        skill_id: str,
        input_data: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """执行机器人 AI 技能.

        Args:
            skill_id: AI 技能 ID.
            input_data: 输入参数.
            context: 上下文参数.

        Returns:
            dict | None: 执行结果或 None (失败时).
        """
        try:
            headers = ExecuteRobotAiSkillHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = ExecuteRobotAiSkillRequest(
                robot_code=self._robot_code,
                skill_id=skill_id,
                input=input_data,
                context=context,
            )
            resp = self._robot_client.execute_robot_ai_skill_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            if resp.body:
                return {"output": getattr(resp.body, "output", None)}
            return None
        except Exception as exc:
            logger.warning(
                "execute_ai_skill 失败 | bot=%s | skill=%s | %s: %s",
                self.name, skill_id, type(exc).__name__, exc,
            )
            return None


class _PluginCapabilityMixin:
    """set_robot_plugin / query_robot_plugin / clear_robot_plugin 实现."""

    # 类型提示: 来自 _base._BotInstance
    name: str
    _robot_code: str
    _token: Any
    _robot_client: Any

    async def set_robot_plugin(
        self,
        plugin_info_list: list[dict[str, Any]],
    ) -> bool:
        """设置机器人插件.

        Args:
            plugin_info_list: 插件信息列表 (e.g. [{"plugin_id": "...", "status": "ENABLE"}]).

        Returns:
            bool: 设置是否成功.
        """
        try:
            headers = SetRobotPluginHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = SetRobotPluginRequest(
                robot_code=self._robot_code,
                plugin_info_list=plugin_info_list,
            )
            self._robot_client.set_robot_plugin_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "set_robot_plugin 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False

    async def query_robot_plugin(
        self,
    ) -> list[dict[str, Any]] | None:
        """查询机器人插件列表.

        Returns:
            list[dict] | None: 插件列表或 None (失败时).
        """
        try:
            headers = QueryRobotPluginHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = QueryRobotPluginRequest(robot_code=self._robot_code)
            resp = self._robot_client.query_robot_plugin_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            if resp.body:
                return getattr(resp.body, "plugin_info_list", None) or []
            return None
        except Exception as exc:
            logger.warning(
                "query_robot_plugin 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return None

    async def clear_robot_plugin(
        self,
    ) -> bool:
        """清除机器人所有插件.

        Returns:
            bool: 清除是否成功.
        """
        try:
            headers = ClearRobotPluginHeaders()
            headers.x_acs_dingtalk_access_token = self._token.access_token
            req = ClearRobotPluginRequest(robot_code=self._robot_code)
            self._robot_client.clear_robot_plugin_with_options(
                req, headers, util_models.RuntimeOptions(),
            )
            return True
        except Exception as exc:
            logger.warning(
                "clear_robot_plugin 失败 | bot=%s | %s: %s",
                self.name, type(exc).__name__, exc,
            )
            return False


__all__ = ["_AICapabilityMixin", "_PluginCapabilityMixin"]
