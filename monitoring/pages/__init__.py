# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""页面包.

每个子模块 (overview/health/handlers/events/logs) 都暴露 ``render_page()``,
由 ``monitoring.main`` 直接按子模块名引用 (见 monitoring/main.py 的 ``PAGES``
硬编码列表). 历史上有过基于字符串名动态 import 的 ``_registry.py`` 中转层,
已删除 — 它依赖 list[str] 字面量与 ``main.py`` 重复定义, 没有真实的 dynamic
dispatch 需求.
"""
