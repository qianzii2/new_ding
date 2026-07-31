# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""事件流页面 - 高信息密度版."""
from collections import Counter

import polars as pl
import streamlit as st

from monitoring.state import StateManager


def render_page():
    """渲染事件流页面."""
    st.subheader("事件流")

    state = StateManager.get_all_state()
    events = list(state.get("events", []))

    counts = Counter(e.type for e in events)
    total = len(events)
    errors = sum(1 for e in events if e.level == "error")
    warnings = sum(1 for e in events if e.level == "warning")

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("总计", total)
    col2.metric("错误", errors)
    col3.metric("警告", warnings)
    col4.metric("类型数", len(counts))

    st.divider()

    selected_types = st.multiselect(
        "过滤类型",
        options=["全部", *counts.keys()],
        default=["全部"],
        horizontal=True,
    )

    if "全部" not in selected_types:
        filtered = [e for e in events if e.type in selected_types]
    else:
        filtered = events

    if counts:
        df_chart = pl.DataFrame({
            "类型": list(counts.keys()),
            "数量": list(counts.values()),
        })
        st.bar_chart(df_chart, x="类型", y="数量", use_container_width=True)

    st.divider()

    st.write(f"**事件列表** ({len(filtered)} 条)")

    if filtered:
        df = pl.DataFrame({
            "时间": [e.timestamp.strftime("%H:%M:%S") for e in filtered[-50:]],
            "类型": [e.type for e in filtered[-50:]],
            "级别": [e.level for e in filtered[-50:]],
            "详情": [str(e.data)[:80] for e in filtered[-50:]],
        })
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.caption("无事件")


__all__ = ["render_page"]
