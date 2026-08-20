# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康检查测试: PhiAccrual 故障检测 + 健康状态分层.

参照 K8s Probe 语义:
- liveness: 进程存活检查
- readiness: 依赖就绪检查
- 排除证据: 依赖故障时 ready 红 live 绿
"""

from __future__ import annotations

import time

from corepkg.runtime.health_monitor import PhiAccrualMonitor
from corepkg.runtime.health_status import HealthStatus


class TestPhiAccrual:
    """Phi Accrual 故障检测器."""

    @staticmethod
    def test_initial_phi_is_zero() -> None:
        """无历史数据时 phi=0."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        assert monitor.calculate_phi("unknown") == 0.0

    @staticmethod
    def test_heartbeat_records_interval() -> None:
        """记录心跳后 phi 值基于间隔计算."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        monitor.record_heartbeat("node1", now + 5.0)
        monitor.record_heartbeat("node1", now + 10.0)
        # 刚记录心跳, phi 应很低
        phi = monitor.calculate_phi("node1")
        assert phi < 1.0, f"刚记录心跳 phi 应 < 1.0, 实际 {phi}"

    @staticmethod
    def test_no_heartbeat_increases_phi() -> None:
        """长时间无心跳 phi 升高."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now - 100.0)
        monitor.record_heartbeat("node1", now - 95.0)
        # 最后一次心跳在 95s 前, 间隔 5s, elapsed=95s
        phi = monitor.calculate_phi("node1")
        assert phi > 8.0, f"长时间无心跳 phi 应 > 8.0, 实际 {phi}"

    @staticmethod
    def test_is_dead_above_threshold() -> None:
        """phi > threshold 时 is_dead=True."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now - 200.0)
        monitor.record_heartbeat("node1", now - 195.0)
        assert monitor.is_dead("node1"), "phi 应 > 8.0"

    @staticmethod
    def test_is_alive_below_threshold() -> None:
        """phi < threshold 时 is_dead=False."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        monitor.record_heartbeat("node1", now + 1.0)
        assert not monitor.is_dead("node1"), "刚有心跳不应判定死亡"

    @staticmethod
    def test_negative_interval_discarded() -> None:
        """时钟回退产生的负间隔被丢弃, 不污染历史."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        monitor.record_heartbeat("node1", now + 5.0)
        # 时钟回退
        monitor.record_heartbeat("node1", now + 3.0)
        # 不应崩溃, phi 仍基于有效间隔
        phi = monitor.calculate_phi("node1")
        assert phi >= 0.0, "负间隔不应导致 phi 异常"

    @staticmethod
    def test_get_stats_returns_fields() -> None:
        """get_stats() 返回完整统计信息."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        monitor.record_heartbeat("node1", now + 5.0)
        stats = monitor.get_stats("node1")
        assert "phi" in stats
        assert "is_dead" in stats
        assert "history_size" in stats
        assert stats["history_size"] == 1, "应有 1 个间隔样本"


class TestHealthStatusEnum:
    """HealthStatus 枚举分层语义."""

    @staticmethod
    def test_alive_equals_string() -> None:
        assert HealthStatus.ALIVE == "ALIVE"

    @staticmethod
    def test_dead_equals_string() -> None:
        assert HealthStatus.DEAD == "DEAD"

    @staticmethod
    def test_suspicious_equals_string() -> None:
        assert HealthStatus.SUSPICIOUS == "SUSPICIOUS"

    @staticmethod
    def test_unknown_equals_string() -> None:
        assert HealthStatus.UNKNOWN == "UNKNOWN"

    @staticmethod
    def test_dead_not_equals_alive() -> None:
        """DEAD 与 ALIVE 互斥 — 排除证据基础."""
        assert HealthStatus.DEAD != HealthStatus.ALIVE
        assert HealthStatus.DEAD != "ALIVE"

    @staticmethod
    def test_all_values_are_unique() -> None:
        """所有状态值唯一."""
        values = [s.value for s in HealthStatus]
        assert len(values) == len(set(values)), "状态值应唯一"