# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""页面注册表 - 通过名称动态分发到对应的页面渲染函数."""
import importlib

_PAGES = ["Overview", "Health", "Handlers", "Events", "Logs"]


def render_page(name: str):
    """根据页面名渲染对应的 Streamlit 页面.

    名称匹配规则: 以页面类名结尾(如 ``render_overview_page`` -> ``Overview``)。
    匹配成功后按小写名称加载 ``monitoring.pages._<page_name>`` 模块并执行其
    ``render_page`` 入口。
    """
    for page in _PAGES:
        if not name.endswith(page):
            continue
        module_name = f"monitoring.pages._{page.lower()}"
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        return module.render_page()
    raise AttributeError(f"module {name!r} not found")
