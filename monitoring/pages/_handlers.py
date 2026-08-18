# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Handler 状态页面 - 高信息密度版."""
import polars as pl
import streamlit as st

from monitoring.state import StateManager


def render_page():
    """渲染 Handler 状态页面.

    历史注记: 这里曾有一张硬编码的"注册表" markdown 表格, 展示 order_query/help/oncall
    三个 handler 及其优先级, 但数据是假的且已过时 (真实 handler 名是 order_help/oncall_today,
    优先级也不对), 且没有 handler 注册表的数据通道可供 monitoring 读取, 故删除, 避免误导.
    """
    st.subheader("Handler 状态")

    state = StateManager.get_all_state()
    events = list(state.get("events", []))

    failed = {}
    for e in events:
        if e.type == "HandlerFailed":
            name = e.data.get("handler_name", "unknown")
            failed[name] = failed.get(name, 0) + 1

    st.write(f"**失败统计** ({len(failed)} 个错误)")
    if failed:
        for name, count in failed.items():
            st.caption(f"- {name}: {count} 次错误")
    else:
        st.caption("无错误")

    st.divider()

    handler_events = [
        e
        for e in events
        if e.type in ("HandlerFailed", "MessageDelivered", "IntentRaised")
    ]

    if handler_events:
        st.write(f"**最近执行** ({len(handler_events[-20:])} 条)")
        df = pl.DataFrame({
            "时间": [e.timestamp.strftime("%H:%M:%S") for e in handler_events[-20:]],
            "类型": [e.type for e in handler_events[-20:]],
            "级别": [e.level for e in handler_events[-20:]],
            "详情": [str(e.data)[:60] for e in handler_events[-20:]],
        })
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.caption("暂无执行记录")


__all__ = ["render_page"]
