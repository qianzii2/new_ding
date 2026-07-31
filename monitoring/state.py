# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""状态管理 - 封装 st.session_state."""
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

import streamlit as st


class HealthStatusEnum(StrEnum):
    """健康状态枚举."""
    ALIVE = "ALIVE"
    SUSPICIOUS = "SUSPICIOUS"
    DEAD = "DEAD"
    UNKNOWN = "UNKNOWN"


@dataclass
class PeerHealthSnapshot:
    """对端健康快照."""
    name: str
    host: str
    port: int
    status: HealthStatusEnum
    phi: float
    last_heartbeat_ago: float | None
    mean_interval: float | None
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class EventRecord:
    """事件记录."""
    type: str
    data: dict[str, Any]
    timestamp: datetime = field(default_factory=datetime.now)
    level: str = "info"


class StateManager:
    """状态管理器 - 封装 session_state."""

    _KEY = "_monitoring_state"

    @staticmethod
    def init():
        """初始化状态."""
        if StateManager._KEY not in st.session_state:
            st.session_state[StateManager._KEY] = {
                "initialized": True,
                "health_data": {},
                "health_history": defaultdict(list),
                "events": deque(maxlen=500),
                "app_lifecycle": "STOPPED",
                "handler_stats": {},
                "message_stats": {
                    "total": 0,
                    "success": 0,
                    "failed": 0,
                },
                "last_update": None,
            }

    @staticmethod
    def get(key: str, default: Any = None) -> Any:
        """获取状态值."""
        StateManager.init()
        return st.session_state[StateManager._KEY].get(key, default)

    @staticmethod
    def set(key: str, value: Any) -> None:
        """设置状态值."""
        StateManager.init()
        st.session_state[StateManager._KEY][key] = value

    @staticmethod
    def update_health(peer_name: str, data: dict[str, Any]) -> None:
        """更新健康数据."""
        StateManager.init()
        state = st.session_state[StateManager._KEY]

        status_str = data.get("status", "UNKNOWN")
        try:
            status = HealthStatusEnum(status_str)
        except ValueError:
            status = HealthStatusEnum.UNKNOWN

        snapshot = PeerHealthSnapshot(
            name=peer_name,
            host=data.get("host", ""),
            port=data.get("port", 0),
            status=status,
            phi=data.get("phi", 0.0),
            last_heartbeat_ago=data.get("last_heartbeat_ago"),
            mean_interval=data.get("mean_interval"),
        )

        state["health_data"][peer_name] = snapshot

        state["health_history"][peer_name].append({
            "phi": snapshot.phi,
            "timestamp": datetime.now(),
        })

        max_history = 100
        if len(state["health_history"][peer_name]) > max_history:
            state["health_history"][peer_name] = deque(
                list(state["health_history"][peer_name])[-max_history:],
                maxlen=max_history
            )

    @staticmethod
    def add_event(event_type: str, data: dict[str, Any], level: str = "info") -> None:
        """添加事件."""
        StateManager.init()
        state = st.session_state[StateManager._KEY]

        if event_type == "HandlerFailed":
            level = "error"
        elif event_type in ("PeerHealthChanged", "PeerDied"):
            level = "warning"

        event = EventRecord(type=event_type, data=data, level=level)
        state["events"].append(event)

    @staticmethod
    def update_app_lifecycle(lifecycle: str) -> None:
        """更新 App 生命周期状态."""
        StateManager.set("app_lifecycle", lifecycle)

    @staticmethod
    def update_message_stats(success: bool) -> None:
        """更新消息统计."""
        StateManager.init()
        state = st.session_state[StateManager._KEY]
        state["message_stats"]["total"] += 1
        if success:
            state["message_stats"]["success"] += 1
        else:
            state["message_stats"]["failed"] += 1

    @staticmethod
    def get_health_history(peer_name: str) -> list[dict]:
        """获取健康历史."""
        StateManager.init()
        return list(st.session_state[StateManager._KEY]["health_history"].get(peer_name, []))

    @staticmethod
    def get_events(limit: int = 100, event_type: str | None = None) -> list[EventRecord]:
        """获取事件列表."""
        StateManager.init()
        events = list(st.session_state[StateManager._KEY]["events"])

        if event_type:
            events = [e for e in events if e.type == event_type]

        return events[-limit:]

    @staticmethod
    def get_all_state() -> dict:
        """获取完整状态快照."""
        StateManager.init()
        return dict(st.session_state[StateManager._KEY])


__all__ = [
    "EventRecord",
    "HealthStatusEnum",
    "PeerHealthSnapshot",
    "StateManager",
]
