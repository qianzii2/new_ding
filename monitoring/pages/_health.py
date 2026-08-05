# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康监控页面 - 高信息密度版."""
import pandas as pd
import streamlit as st

# HealthStatus 唯一来源是 corepkg;这里 import 仅为 enum 比较用.
from corepkg.runtime.health_monitor import HealthStatus
from monitoring.components.metrics import render_phi_indicator, render_status_badge
from monitoring.state import StateManager


def render_page():
    """渲染健康监控页面."""
    st.subheader("健康监控")

    state = StateManager.get_all_state()
    health_data = state.get("health_data", {})
    peers = list(health_data.values())

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("总计", len(peers))
    with col2:
        alive = sum(1 for p in peers if p.status == HealthStatus.ALIVE)
        st.metric("在线", alive)
    with col3:
        suspicious = sum(1 for p in peers if p.status == HealthStatus.SUSPICIOUS)
        st.metric("可疑", suspicious)
    with col4:
        dead = sum(1 for p in peers if p.status == HealthStatus.DEAD)
        st.metric("死亡", dead)

    st.divider()

    tab1, tab2 = st.tabs(["列表", "趋势"])

    with tab1:
        if peers:
            df_data = []
            for peer in peers:
                df_data.append({
                    "节点": peer.name,
                    "状态": render_status_badge(peer.status.value),
                    "φ": render_phi_indicator(peer.phi),
                    "心跳": f"{peer.last_heartbeat_ago:.1f}s" if peer.last_heartbeat_ago else "-",
                    "间隔": f"{peer.mean_interval:.1f}s" if peer.mean_interval else "-",
                })
            df = pd.DataFrame(df_data)
            st.dataframe(df, use_container_width=True, hide_index=True, column_config={
                "状态": st.column_config.Column(width="small"),
                "φ": st.column_config.Column(width="small"),
            })
        else:
            st.caption("暂无节点数据")

    with tab2:
        if peers:
            selected = st.selectbox("选择节点", [p.name for p in peers])
            history = StateManager.get_health_history(selected)
            if history:
                df_hist = pd.DataFrame(history)
                df_hist["time"] = pd.to_datetime(df_hist["timestamp"], format="mixed")
                st.line_chart(
                    df_hist.set_index("time")["phi"],
                    height=200,
                    use_container_width=True,
                )
                c1, c2 = st.columns(2)
                with c1:
                    st.metric("最大 φ", f"{df_hist['phi'].max():.2f}")
                with c2:
                    st.metric("当前 φ", f"{peers[[p.name for p in peers].index(selected)].phi:.2f}")
            else:
                st.caption("暂无历史数据")
        else:
            st.caption("暂无数据")


__all__ = ["render_page"]
