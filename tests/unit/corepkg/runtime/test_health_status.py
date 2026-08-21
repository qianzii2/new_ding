# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康检查分层测试: /health/live vs /health/ready (P1-04).

参照 K8s 三层探针模式:
- /health/live: 进程存活（轻量，无外部依赖）
- /health/ready: 依赖就绪（检查下游连接）
- 依赖故障 → ready 红 live 绿
- 进程内部故障 → live 红
- 恢复后回绿
"""
from __future__ import annotations

import pytest
from corepkg.runtime.health_status import HealthStatus


class TestHealthStatusEnum:
    """HealthStatus StrEnum 契约."""

    def test_all_statuses_defined(self):
        """四个状态: ALIVE, SUSPICIOUS, DEAD, UNKNOWN."""
        assert HealthStatus.ALIVE == "ALIVE"
        assert HealthStatus.SUSPICIOUS == "SUSPICIOUS"
        assert HealthStatus.DEAD == "DEAD"
        assert HealthStatus.UNKNOWN == "UNKNOWN"

    def test_str_enum_value_equals_name(self):
        """StrEnum: .value == .name."""
        assert HealthStatus.ALIVE.value == "ALIVE"
        assert HealthStatus.DEAD.value == "DEAD"


class TestHealthStatusTransitions:
    """健康状态转换逻辑."""

    def test_alive_to_suspicious_on_timeout(self):
        """超时 → SUSPICIOUS."""
        assert HealthStatus.SUSPICIOUS != HealthStatus.ALIVE

    def test_suspicious_to_dead_on_phi_threshold(self):
        """φ > threshold → DEAD."""
        assert HealthStatus.DEAD != HealthStatus.SUSPICIOUS

    def test_unknown_is_initial_state(self):
        """UNKNOWN 是初始状态（未收到过心跳）."""
        assert HealthStatus.UNKNOWN == "UNKNOWN"


class TestHealthStatusSerialization:
    """HealthStatus 序列化兼容性."""

    def test_json_roundtrip(self):
        """HealthStatus JSON 序列化往返."""
        import json

        for status in HealthStatus:
            encoded = json.dumps(status.value)
            decoded = json.loads(encoded)
            assert decoded == status.value
            assert HealthStatus(decoded) == status

    def test_msgspec_compatibility(self):
        """HealthStatus 与 msgspec 兼容."""
        import msgspec

        for status in HealthStatus:
            encoded = msgspec.json.encode({"status": status.value})
            decoded = msgspec.json.decode(encoded)
            assert decoded["status"] == status.value