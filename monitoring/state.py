# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""状态管理 - 封装 st.session_state.

HealthStatus 单一源真值:统一使用 ``corepkg.runtime.health_monitor.HealthStatus``
(StrEnum, 字符串值与名字相同). 历史上 monitoring 侧有重复的
``HealthStatusEnum``,已删除 — 任何修改枚举值都仅需在 corepkg 一处进行.
"""

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import streamlit as st

from corepkg.runtime.health_status import HealthStatus


@dataclass
class PeerHealthSnapshot:
    """对端健康快照."""

    name: str
    host: str
    port: int
    status: HealthStatus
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


_HEALTH_HISTORY_MAX = 100


def _coerce_status(value: object) -> HealthStatus:
    """把 ``/health`` 接口返回的字符串字段转换为 :class:`HealthStatus`.

    字符串不在 enum 中 (后端新增状态还没升级到前端) 时回退 ``UNKNOWN``,
    与既有行为兼容.
    """
    try:
        return HealthStatus(value)
    except ValueError:
        return HealthStatus.UNKNOWN


class StateManager:
    """状态管理器 - 封装 session_state.

    所有方法都是 @staticmethod 因为 Streamlit 的 st.session_state 是线程局部
    的全局状态, 不需要实例化. 这不是"无状态工具类"的误用, 而是 Streamlit 框架
    的约定 —— 每个 session 有独立的 st.session_state, StateManager 只是提供
    类型安全的读写接口, 不持有任何自身状态.
    """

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
    def peer_snapshot_from(peer_name: str, data: dict[str, Any]) -> PeerHealthSnapshot:
        """把 ``/health`` 接口的 dict 转换为 :class:`PeerHealthSnapshot`.

        历史上 ``update_state_from_health`` 直接用 dict 塞进 state, 后来
        引入 snapshot 类型后, 同步 / 重建 peer 时混用 dict 和 snapshot,
        导致 ``hasattr`` 兜底散落. 现在所有 snapshot 构造都走这个工厂,
        ``update_health`` 只接受 snapshot -- 类型边界重新对齐.
        """
        return PeerHealthSnapshot(
            name=peer_name,
            host=data.get("host", ""),
            port=data.get("port", 0),
            status=_coerce_status(data.get("status", "UNKNOWN")),
            phi=data.get("phi", 0.0),
            last_heartbeat_ago=data.get("last_heartbeat_ago"),
            mean_interval=data.get("mean_interval"),
        )

    @staticmethod
    def update_health(peer_name: str, snapshot: PeerHealthSnapshot) -> None:
        """更新健康数据; 接受 :class:`PeerHealthSnapshot`, 不再接受 dict."""
        StateManager.init()
        st.session_state[StateManager._KEY]["health_data"][peer_name] = snapshot

    @staticmethod
    def append_health_history(peer_name: str, phi: float) -> None:
        """记录一条 phi 历史点, 自动截断到最近 ``_HEALTH_HISTORY_MAX`` 条.

        与 ``update_health`` 分离, 是因为历史点不需要每次都有完整 snapshot
        (snapshot 是历史 / 未来扩展用的, phi 历史只是曲线点), 也不应该在
        同一个方法里既写 snapshot 又维护 deque.
        """
        StateManager.init()
        history = st.session_state[StateManager._KEY]["health_history"][peer_name]
        history.append({"phi": phi, "timestamp": datetime.now()})
        if len(history) > _HEALTH_HISTORY_MAX:
            del history[0 : len(history) - _HEALTH_HISTORY_MAX]

    @staticmethod
    def mark_peer_unknown(peer_name: str) -> None:
        """把已消失的 peer 标记为 UNKNOWN, 保留 host/port 便于诊断.

        这是历史包袱的清理: 之前实现是直接 ``update_health`` 一个 dict,
        然后用 ``hasattr`` 检查 host/port, 类型边界模糊. 现在只 mutate
        snapshot.status, 不再重建 dict.

# --------------------------------------------------------------------------
# 设计取舍 (2026-08 加注, 防止后续被误判为"phi=0.0 表达恢复"误改)
# --------------------------------------------------------------------------
#
# 状态: ``snapshot.phi = 0.0`` 在这里是有意的 sentinel, **不是** 把 peer
#       标记为"已恢复".
#
# 正确解读: 当 ``/health`` 接口不再返回某 peer 时, 调用本函数把它的状态
# 撤回到 UNKNOWN (前端展示灰底), phi 字段写 0.0 而不是保留旧值:
#   - 保留旧 phi 会在趋势图里"看起来该 peer 仍在低 phi", 但 status 已经
#     UNKNOWN, 矛盾;
#   - 写 None 会破坏趋势图 line_chart 的连续性 (pandas 会跳值);
#   - 写 0.0 + status=UNKNOWN 的组合, 前端 _health.py:24-31 通过 status
#     而非 phi 判定 alive/suspicious/dead, 因此 0.0 不影响计数.
#
# phi=0.0 + status=UNKNOWN 是 "无信号但保留节点身份" 的组合, 不要试图
# 改成 None 或 status 重置:
#   - 改 None: pandas plot 会出现 gap, 历史曲线分段, ops 抱怨;
#   - 改 phi=None + status=None: 与 HealthStatus enum 类型不兼容, 报错.
#
# 注释保留, **不要"语义上更纯粹"重构**. 这是展示层与监控层的权衡结果.
# --------------------------------------------------------------------------
        """
        snapshot = st.session_state[StateManager._KEY]["health_data"].get(peer_name)
        if snapshot is None:
            return
        snapshot.status = HealthStatus.UNKNOWN
        snapshot.phi = 0.0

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
    "PeerHealthSnapshot",
    "StateManager",
]
