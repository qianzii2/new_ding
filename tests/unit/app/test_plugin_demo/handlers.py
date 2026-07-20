# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Test-only plugin 包,验证 plugin manifest 加载链。.

模块顶层副作用:import 此模块时 side_effect_loaded() 会执行。
register(app) 在 trusted=True 时被 install_plugin 调用。
"""

from typing import Any

side_effects: list[str] = []


def side_effect_loaded() -> None:
    """记录模块已被 import,供测试断言。."""
    side_effects.append("loaded")


def register(app: Any) -> None:
    """trusted=True 时由 install_plugin 主动调,装入测试 dep 标记。."""
    app.register_dep(plugin_demo_marker="installed")


# 模块导入时立即触发副作用 — 这才是 handler_module 的真正"@handler"模式:
# 业务代码在模块顶层注册 handler。
side_effect_loaded()
