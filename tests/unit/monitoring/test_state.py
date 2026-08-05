# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""monitoring/state.py 单元测试.

覆盖 HealthStatus 统一后的字符串转换、ValueError fallback 等行为.
不依赖 streamlit (StateManager 仍可单独 import,只是 init() 会触发 streamlit);
用 monkeypatch 替换 _KEY dict 来测试.
"""

from __future__ import annotations

from datetime import datetime

from corepkg.runtime.health_monitor import HealthStatus


class _TestStatusStringConversion:
    @staticmethod
    def test_alive_roundtrip() -> None:
        # 字符串 -> enum
        assert HealthStatus("ALIVE") is HealthStatus.ALIVE
        # enum -> 字符串 (StrEnum .value == name)
        assert HealthStatus.ALIVE.value == "ALIVE"

    @staticmethod
    def test_all_status_values_match() -> None:
        for status in HealthStatus:
            assert status.value == status.name


# ---------------------------------------------------------------------------
# PeerHealthSnapshot 直接构造测试
# ---------------------------------------------------------------------------


class _TestPeerHealthSnapshot:
    @staticmethod
    def test_default_timestamp() -> None:
        from monitoring.state import PeerHealthSnapshot

        snap = PeerHealthSnapshot(
            name="peer1",
            host="localhost",
            port=8080,
            status=HealthStatus.ALIVE,
            phi=0.5,
            last_heartbeat_ago=1.0,
            mean_interval=5.0,
        )
        assert isinstance(snap.timestamp, datetime)
        assert snap.status is HealthStatus.ALIVE


# ---------------------------------------------------------------------------
# HealthStatus 替换 HealthStatusEnum 后兼容性
# ---------------------------------------------------------------------------


class _TestHealthStatusEnumRemoved:
    @staticmethod
    def test_health_status_enum_no_longer_exists() -> None:
        """HealthStatusEnum 已删除,只有 corepkg 的 HealthStatus."""
        import monitoring.state as state_mod

        assert not hasattr(state_mod, "HealthStatusEnum")
        assert hasattr(state_mod, "PeerHealthSnapshot")

    @staticmethod
    def test_state_module_exports_correct_symbols() -> None:
        import monitoring.state as state_mod

        assert "HealthStatusEnum" not in state_mod.__all__
        assert "PeerHealthSnapshot" in state_mod.__all__
        assert "StateManager" in state_mod.__all__
        assert "EventRecord" in state_mod.__all__


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestPeerHealthSnapshot = _TestPeerHealthSnapshot
TestHealthStatusEnumRemoved = _TestHealthStatusEnumRemoved
TestStatusStringConversion = _TestStatusStringConversion


__all__ = [
    "TestHealthStatusEnumRemoved",
    "TestPeerHealthSnapshot",
    "TestStatusStringConversion",
]
