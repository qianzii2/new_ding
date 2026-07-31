# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""指标组件 - 高信息密度版."""
from typing import Any

import streamlit as st


def render_metric_card(
    label: str,
    value: Any,
    delta: Any = None,
    help_text: str = "",
    color: str = "blue",
) -> None:
    """紧凑型指标卡片."""
    color_map = {
        "blue": "#1f77b4",
        "green": "#27ae60",
        "red": "#e74c3c",
        "yellow": "#f39c12",
        "gray": "#7f8c8d",
    }
    css_color = color_map.get(color, color_map["blue"])

    st.markdown(
        f"""
        <div style="
            border-left: 3px solid {css_color};
            padding: 8px 12px;
            margin: 4px 0;
            background: #f8f9fa;
            border-radius: 0 4px 4px 0;
        ">
            <div style="font-size: 11px; color: #7f8c8d; text-transform: uppercase;">{label}</div>
            <div style="font-size: 20px; font-weight: 600; color: #2c3e50;">{value}</div>
            {(
                f'<div style="font-size: 10px; color: #95a5a6;">{help_text}</div>'
                if help_text
                else ''
            )}
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_status_badge(status: str, size: str = "small") -> str:
    """紧凑状态徽章."""
    status_config = {
        "ALIVE": ("#27ae60", "ON"),
        "READY": ("#27ae60", "ON"),
        "STARTING": ("#3498db", "START"),
        "STOPPING": ("#f39c12", "STOP"),
        "STOPPED": ("#95a5a6", "OFF"),
        "DEAD": ("#e74c3c", "OFF"),
        "SUSPICIOUS": ("#f39c12", "WARN"),
        "UNKNOWN": ("#95a5a6", "?"),
    }

    config = status_config.get(status.upper(), status_config["UNKNOWN"])
    color, text = config

    return (
        f'<span style="background:{color};color:white;'
        f'padding:1px 6px;border-radius:3px;'
        f'font-size:10px;font-weight:600">{text}</span>'
    )


def render_phi_indicator(phi: float, threshold: float = 8.0) -> str:
    """紧凑 phi 指示器."""
    if phi < 4:
        color = "#27ae60"
    elif phi < threshold:
        color = "#f39c12"
    else:
        color = "#e74c3c"

    return f'<span style="color:{color};font-weight:600">φ={phi:.1f}</span>'


def render_event_badge(event_type: str, level: str = "info") -> str:
    """紧凑事件徽章."""
    level_colors = {
        "info": "#3498db",
        "warning": "#f39c12",
        "error": "#e74c3c",
        "success": "#27ae60",
    }
    color = level_colors.get(level, level_colors["info"])
    return (
        f'<span style="background:{color};color:white;'
        f'padding:1px 4px;border-radius:2px;'
        f'font-size:9px">{event_type}</span>'
    )


def render_log_level_badge(level: str) -> str:
    """紧凑日志级别徽章."""
    level_config = {
        "DEBUG": ("#95a5a6", "DBG"),
        "INFO": ("#3498db", "INF"),
        "WARNING": ("#f39c12", "WRN"),
        "ERROR": ("#e74c3c", "ERR"),
        "CRITICAL": ("#8e44ad", "CRT"),
    }
    color, short = level_config.get(level.upper(), ("#95a5a6", level[:3]))
    return (
        f'<span style="background:{color};color:white;'
        f'padding:0 4px;border-radius:2px;'
        f'font-size:9px;font-family:monospace">{short}</span>'
    )


__all__ = [
    "render_event_badge",
    "render_log_level_badge",
    "render_metric_card",
    "render_phi_indicator",
    "render_status_badge",
]
