# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""日志页面 - 高信息密度版."""
import asyncio
import re

import polars as pl
import streamlit as st

from monitoring.data_collector import create_collector


def render_page():
    """渲染日志页面."""
    st.subheader("日志")

    col_path, col_level, col_search = st.columns([2, 2, 3])

    with col_path:
        log_path = st.text_input("路径", value="logs/app.log", label_visibility="collapsed")

    with col_level:
        levels = st.multiselect(
            "级别",
            options=["DEBUG", "INFO", "WARNING", "ERROR"],
            default=["INFO", "WARNING", "ERROR"],
            label_visibility="collapsed",
        )

    with col_search:
        keyword = st.text_input("搜索", placeholder="关键词或正则", label_visibility="collapsed")

    collector = create_collector(
        type("Config", (), {"log_file_path": log_path, "max_log_lines": 500})()
    )
    # read_recent_logs 现在是 async;在 Streamlit 同步 page 渲染上下文里
    # 走 asyncio.run 触发单次事件循环,把 aiofiles 异步 IO 跑完.
    # 同一次 rerun 期间 fetch_and_update 也用 asyncio.run,顺序串行不冲突.
    logs = asyncio.run(collector.read_recent_logs(500))

    if not logs:
        st.caption(f"文件不存在: {log_path}")
        return

    filtered = []
    for log in logs:
        level = log.get("level", "INFO")
        if level not in levels:
            continue
        if keyword:
            msg = log.get("message", "")
            if keyword.startswith("^") or "*" in keyword or "+" in keyword:
                try:
                    if not re.search(keyword, msg):
                        continue
                except re.error:
                    pass
            elif keyword.lower() not in msg.lower():
                continue
        filtered.append(log)

    st.caption(f"显示 {len(filtered)}/{len(logs)} 条")

    if filtered:
        df = pl.DataFrame({
            "时间": [log.get("timestamp", "")[11:19] for log in filtered[-200:]],
            "级别": [log.get("level", "") for log in filtered[-200:]],
            "Logger": [log.get("logger", "-") for log in filtered[-200:]],
            "消息": [log.get("message", "")[:100] for log in filtered[-200:]],
        })
        st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.caption("无匹配日志")


__all__ = ["render_page"]
