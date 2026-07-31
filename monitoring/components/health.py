# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康监控组件."""
import polars as pl
import streamlit as st

from monitoring.state import PeerHealthSnapshot


def render_health_table(peers: list[PeerHealthSnapshot]) -> pl.DataFrame:
    """渲染健康表格."""
    data = pl.DataFrame({
        "节点": [peer.name for peer in peers],
        "状态": [peer.status.value for peer in peers],
        "φ": [f"{peer.phi:.2f}" for peer in peers],
        "心跳": [
            f"{peer.last_heartbeat_ago:.1f}s" if peer.last_heartbeat_ago else "N/A"
            for peer in peers
        ],
    })
    return data


def render_phi_history_chart(history: list[dict], peer_name: str) -> None:
    """渲染 phi 历史图."""
    if history:
        df = pl.DataFrame(history)
        df = df.with_columns(
            pl.col("timestamp").str.to_datetime(format="mixed")
        )
        st.line_chart(df, x="timestamp", y="phi", height=150, use_container_width=True)


__all__ = ["render_health_table", "render_phi_history_chart"]
