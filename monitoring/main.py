# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Streamlit 监控主入口 - 简洁版."""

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

    ``fetch_health`` / ``read_recent_logs`` 内部已吃掉异常并返回空结果,
    本函数正常路径几乎不会抛. 这里的兜底 ``except Exception`` 是为了:
    1) Streamlit polling 循环不会因偶发渲染错误直接退出 (raise 会终止整页);
    2) 不让任何单次拉取失败把 ``_last_update`` 时间戳打断, 监控面板仍能看到
       "最后一次成功拉取" 的时间, 而非变成 "-".
    错误摘要写到 ``_last_error`` 给 sidebar 显示 (见 main() 下方).
    """
    try:
        health = await st.session_state._collector.fetch_health()
        st.session_state._collector.update_state_from_health(health)
        logs = await st.session_state._collector.read_recent_logs(100)
        st.session_state._collector.parse_events_from_logs(logs)
        st.session_state._last_update = datetime.now()
        st.session_state._last_error = ""
    except Exception as exc:  # noqa: BLE001 - 见函数 docstring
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
