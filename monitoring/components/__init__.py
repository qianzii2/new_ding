# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""UI 组件.

历史 bug: 此处曾 ``from monitoring.components.health import render_health_card,
render_phi_gauge``, 但 ``health.py`` 里只有 ``render_health_table`` /
``render_phi_history_chart`` (且二者从未被任何页面使用, 属死代码). 该 import
会在 ``import monitoring.components`` 时抛 ImportError, 只是没有页面走这条路径
才未暴露. 死代码的 ``health.py`` 已删除, 此处只 re-export metrics 组件.
"""
from monitoring.components.metrics import render_metric_card, render_status_badge

__all__ = ["render_metric_card", "render_status_badge"]
