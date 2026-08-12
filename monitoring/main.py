# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Streamlit 监控主入口 - 简洁版.

PR #2 monitoring SSE: ``fetch_and_update`` 主路径改为 SSE 事件流消费,
日志 parse 降为 legacy fallback (collect_once 内部自动处理).
"""

import asyncio
from datetime import datetime

import streamlit as st

from monitoring.config import get_config
from monitoring.data_collector import DataCollector
from monitoring.pages import _events, _handlers, _health, _logs, _overview
from monitoring.state import StateManager

st.set_page_config(
    page_title="new_ding Monitor",
    layout="wide",
)

PAGES = [
    st.Page(_overview.render_page, title="概览", default=True),
    st.Page(_health.render_page, title="健康"),
    st.Page(_handlers.render_page, title="Handler"),
    st.Page(_events.render_page, title="事件"),
    st.Page(_logs.render_page, title="日志"),
]


def init_session_state():
    """初始化 session 状态."""
    if "_collector" not in st.session_state:
        st.session_state._collector = DataCollector(get_config())
    if "_config" not in st.session_state:
        st.session_state._config = get_config()
    if "_last_error" not in st.session_state:
        st.session_state._last_error = ""
    StateManager.init()


async def fetch_and_update():
    """异步获取并更新数据.

    PR #2 SSE: 主路径使用 ``collect_once()`` (内部先尝试 SSE 采样,
    SSE 失败自动回退日志 parse). 这样 monitoring 页面无需感知 SSE 细节,
    保持原有用法不变.
    """
    try:
        health = await st.session_state._collector.fetch_health()
        st.session_state._collector.update_state_from_health(health)
        # PR #2: collect_once 内部处理 SSE vs 日志 parse 的双轨 fallback
        await st.session_state._collector.collect_once()
        st.session_state._last_update = datetime.now()
        st.session_state._last_error = ""
    except Exception as exc:  # noqa: BLE001
        st.session_state._last_error = f"{type(exc).__name__}: {exc}"


def main():
    """主函数."""
    init_session_state()

    pg = st.navigation(PAGES)

    with st.sidebar:
        st.caption(f"端点: {st.session_state._config.health_endpoint}")
        last_update = st.session_state.get("_last_update")
        update_str = last_update.strftime("%H:%M:%S") if last_update else "-"
        st.caption(f"更新: {update_str}"[:40])

        last_error = st.session_state.get("_last_error", "")
        if last_error:
            st.caption(f"⚠ {last_error[:60]}")

        auto = st.checkbox("自动刷新", value=True)
        default_interval = st.session_state._config.refresh_interval
        interval = st.slider(
            "间隔(s)",
            1,
            30,
            default_interval,
            label_visibility="collapsed",
        )

        if interval != st.session_state._config.refresh_interval:
            st.session_state._config = get_config(refresh_interval=interval)

    if auto:
        asyncio.run(fetch_and_update())

    pg.run()


if __name__ == "__main__":
    main()
