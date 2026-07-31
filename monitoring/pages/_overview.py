# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""概览仪表盘页面 - 高信息密度版."""
import polars as pl
import streamlit as st

from monitoring.components.metrics import (
    render_event_badge,
    render_metric_card,
    render_phi_indicator,
    render_status_badge,
)
from monitoring.state import StateManager


def render_page():
    """渲染概览页面."""
    st.subheader("概览")

    state = StateManager.get_all_state()

    col1, col2, col3, col4, col5 = st.columns(5)

    with col1:
        lifecycle = state.get("app_lifecycle", "STOPPED")
        st.markdown(render_status_badge(lifecycle, "medium"), unsafe_allow_html=True)
        st.caption("App 状态")

    with col2:
        health_data = state.get("health_data", {})
        alive = sum(
            1
            for p in health_data.values()
            if hasattr(p, "status") and p.status.value == "ALIVE"
        )
        total = len(health_data)
        st.markdown(f"**{alive}/{total}**")
        st.caption("健康节点")

    with col3:
        events = list(state.get("events", []))
        error_count = sum(1 for e in events if e.level == "error")
        color = "red" if error_count > 0 else "gray"
        render_metric_card("错误", error_count, color=color)

    with col4:
        msg_stats = state.get("message_stats", {})
        total = msg_stats.get("total", 0)
        render_metric_card("消息", total, color="blue")

    with col5:
        handlers = state.get("handler_stats", {})
        st.markdown(f"**{len(handlers)}**")
        st.caption("Handler")

    st.divider()

    col_left, col_right = st.columns([3, 1])

    with col_left:
        render_health_overview(state)

    with col_right:
        render_recent_events(state)


def render_health_overview(state: dict) -> None:
    """渲染健康概览."""
    st.write("**节点健康**")

    health_data = state.get("health_data", {})

    if not health_data:
        st.caption("暂无数据")
        return

    peers = list(health_data.values())

    df = pl.DataFrame({
        "节点": [peer.name for peer in peers],
        "状态": [render_status_badge(peer.status.value) for peer in peers],
        "φ": [render_phi_indicator(peer.phi) for peer in peers],
        "心跳": [
            f"{peer.last_heartbeat_ago:.0f}s" if peer.last_heartbeat_ago else "-"
            for peer in peers
        ],
    })
    st.dataframe(df, use_container_width=True, hide_index=True, column_config={
        "状态": st.column_config.Column(width="small"),
        "φ": st.column_config.Column(width="small"),
    })

    with st.expander("φ 趋势"):
        for peer in peers[:3]:
            history = StateManager.get_health_history(peer.name)
            if history:
                df_hist = pl.DataFrame(history)
                df_hist = df_hist.with_columns(
                    pl.col("timestamp").str.to_datetime(format="mixed")
                )
                st.line_chart(
                    df_hist, x="timestamp", y="phi",
                    height=100,
                    use_container_width=True,
                )


def render_recent_events(state: dict) -> None:
    """渲染最近事件."""
    st.write("**最近事件**")

    events = list(state.get("events", []))
    recent = events[-8:] if len(events) > 8 else events

    if not recent:
        st.caption("无事件")
        return

    for event in reversed(recent):
        cols = st.columns([3, 1])
        with cols[0]:
            badge = render_event_badge(event.type, event.level)
            time_str = event.timestamp.strftime("%H:%M:%S")
            st.markdown(
                f"{badge} {time_str}",
                unsafe_allow_html=True,
            )
        with cols[1]:
            st.caption(event.level)


__all__ = ["render_page"]
