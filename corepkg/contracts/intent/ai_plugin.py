# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""AI 技能 + 机器人插件管理 Intent."""

from __future__ import annotations

from typing import Any, Literal

import msgspec

from ._base import Intent


class ExecuteAiSkillIntent(Intent, frozen=True, kw_only=True):
    """执行 AI 技能意图."""

    kind: Literal["execute_ai_skill"] = "execute_ai_skill"  # type: ignore[assignment]
    skill_id: str = ""
    input: dict[str, Any] = msgspec.field(default_factory=dict)
    context: dict[str, Any] = msgspec.field(default_factory=dict)


class SetRobotPluginIntent(Intent, frozen=True, kw_only=True):
    """设置机器人插件意图."""

    kind: Literal["set_robot_plugin"] = "set_robot_plugin"  # type: ignore[assignment]
    plugin_info_list: list[dict[str, Any]] = msgspec.field(default_factory=list)


class QueryRobotPluginIntent(Intent, frozen=True, kw_only=True):
    """查询机器人插件意图."""

    kind: Literal["query_robot_plugin"] = "query_robot_plugin"  # type: ignore[assignment]


class ClearRobotPluginIntent(Intent, frozen=True, kw_only=True):
    """清除机器人插件意图."""

    kind: Literal["clear_robot_plugin"] = "clear_robot_plugin"  # type: ignore[assignment]


__all__ = [
    "ClearRobotPluginIntent",
    "ExecuteAiSkillIntent",
    "QueryRobotPluginIntent",
    "SetRobotPluginIntent",
]