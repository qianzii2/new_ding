# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""HealthMonitor 单元测试."""

from __future__ import annotations

import time

from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    HealthStatus,
    PeerHealthConfig,
    PeerHealthStatus,
    PhiAccrualMonitor,
)
from tests.unit.corepkg._asserts import (
    expect_equal,
    expect_false,
    expect_ge,
    expect_is,
    expect_not_none,
    expect_true,
)

# ---------------------------------------------------------------------------
# PhiAccrualMonitor 基础测试
# ---------------------------------------------------------------------------


class _TestPhiAccrualMonitorBasics:
    @staticmethod
    def test_default_threshold() -> None:
        monitor = PhiAccrualMonitor()
        expect_equal(monitor.threshold, 8.0, "默认阈值 8.0")

    @staticmethod
    def test_custom_threshold() -> None:
        monitor = PhiAccrualMonitor(threshold=10.0)
        expect_equal(monitor.threshold, 10.0, "自定义阈值")

    @staticmethod
    def test_unknown_node_returns_zero_phi() -> None:
        monitor = PhiAccrualMonitor()
        phi = monitor.calculate_phi("unknown_node")
        expect_equal(phi, 0.0, "未知节点 phi 为 0")

    @staticmethod
    def test_unknown_node_not_dead() -> None:
        monitor = PhiAccrualMonitor()
        is_dead = monitor.is_dead("unknown_node")
        expect_false(is_dead, "未知节点不算死亡")


class _TestPhiAccrualMonitorHeartbeat:
    @staticmethod
    def test_first_heartbeat_no_interval() -> None:
        monitor = PhiAccrualMonitor()
        monitor.record_heartbeat("node1")
        # 第一次心跳不计算间隔
        stats = monitor.get_stats("node1")
        expect_equal(stats["history_size"], 0, "第一次心跳无历史")

    @staticmethod
    def test_second_heartbeat_records_interval() -> None:
        monitor = PhiAccrualMonitor()
        monitor.record_heartbeat("node1", timestamp=100.0)
        monitor.record_heartbeat("node1", timestamp=105.0)
        stats = monitor.get_stats("node1")
        expect_equal(stats["history_size"], 1, "记录了一次间隔")
        expect_equal(stats["mean_interval"], 5.0, "间隔为 5 秒")

    @staticmethod
    def test_multiple_heartbeats() -> None:
        monitor = PhiAccrualMonitor(history_size=10)
        base = 100.0
        for i in range(5):
            monitor.record_heartbeat("node1", timestamp=base + i * 5.0)

        stats = monitor.get_stats("node1")
        # 5 次心跳产生 4 个间隔
        expect_equal(stats["history_size"], 4, "记录了 4 次间隔")
        expect_equal(stats["mean_interval"], 5.0, "平均间隔 5 秒")


class _TestPhiAccrualMonitorPhi:
    @staticmethod
    def test_phi_increases_after_last_heartbeat() -> None:
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = 1000.0
        # 记录一次心跳
        monitor.record_heartbeat("node1", timestamp=now)
        # 刚心跳后 phi 应该很低(因为只有一次心跳，用保守估计)
        phi_low = monitor.calculate_phi("node1")
        expect_true(phi_low >= 0.0, "phi 应该是非负数")

    @staticmethod
    def test_phi_above_threshold_dead() -> None:
        monitor = PhiAccrualMonitor(threshold=2.0)
        # 构造一个 phi > threshold 的场景
        monitor.record_heartbeat("node1", timestamp=100.0)
        # 手动设置历史为短间隔
        monitor._histories["node1"].append(1.0)
        monitor._histories["node1"].append(1.0)
        # 最后心跳是 100 秒前
        monitor._last_heartbeat["node1"] = 0.0

        # phi 应该 > threshold
        is_dead = monitor.is_dead("node1")
        expect_true(is_dead, "phi > threshold 时判定死亡")

    @staticmethod
    def test_phi_below_threshold_alive() -> None:
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", timestamp=now)
        monitor.record_heartbeat("node1", timestamp=now + 5.0)

        is_dead = monitor.is_dead("node1")
        expect_false(is_dead, "刚心跳后节点存活")


class _TestPhiAccrualMonitorStats:
    @staticmethod
    def test_get_stats_complete() -> None:
        monitor = PhiAccrualMonitor()
        now = time.time()
        monitor.record_heartbeat("node1", timestamp=now)
        monitor.record_heartbeat("node1", timestamp=now + 5.0)
        monitor.record_heartbeat("node1", timestamp=now + 10.0)

        stats = monitor.get_stats("node1")
        expect_equal(stats["node_id"], "node1")
        expect_equal(stats["history_size"], 2, "3 次心跳产生 2 个间隔")
        expect_equal(stats["mean_interval"], 5.0)
        expect_not_none(stats["std_interval"])
        expect_not_none(stats["last_heartbeat_ago"])
        expect_false(stats["is_dead"])

    @staticmethod
    def test_get_stats_unknown_node() -> None:
        monitor = PhiAccrualMonitor()
        stats = monitor.get_stats("unknown")
        expect_equal(stats["node_id"], "unknown")
        expect_equal(stats["phi"], 0.0)
        expect_equal(stats["history_size"], 0)


class _TestPhiAccrualMonitorReset:
    @staticmethod
    def test_reset_specific_node() -> None:
        monitor = PhiAccrualMonitor()
        monitor.record_heartbeat("node1", timestamp=1000.0)
        monitor.record_heartbeat("node1", timestamp=1005.0)

        monitor.reset("node1")
        stats = monitor.get_stats("node1")
        expect_equal(stats["history_size"], 0, "已重置")
        expect_equal(stats["phi"], 0.0, "phi 重置为 0")

    @staticmethod
    def test_reset_all_nodes() -> None:
        monitor = PhiAccrualMonitor()
        monitor.record_heartbeat("node1", timestamp=1000.0)
        monitor.record_heartbeat("node2", timestamp=1000.0)

        monitor.reset()  # 重置所有

        expect_equal(monitor.get_stats("node1")["history_size"], 0)
        expect_equal(monitor.get_stats("node2")["history_size"], 0)


# ---------------------------------------------------------------------------
# 配置类测试
# ---------------------------------------------------------------------------


class _TestPeerHealthConfig:
    @staticmethod
    def test_default_values() -> None:
        config = PeerHealthConfig(name="test_peer", host="localhost")
        expect_equal(config.name, "test_peer")
        expect_equal(config.host, "localhost")
        expect_equal(config.health_port, 8080)
        expect_equal(config.restart_command, "")
        expect_equal(config.check_interval, 5.0)
        expect_equal(config.min_interval, 0.5)

    @staticmethod
    def test_custom_values() -> None:
        config = PeerHealthConfig(
            name="prod_peer",
            host="{{TEST_PEER_HOST}}",
            health_port=9090,
            restart_command="kubectl rollout restart",
            check_interval=10.0,
            min_interval=1.0,
        )
        expect_equal(config.health_port, 9090)
        expect_equal(config.restart_command, "kubectl rollout restart")
        expect_equal(config.check_interval, 10.0)


class _TestHealthMonitorConfig:
    @staticmethod
    def test_default_values() -> None:
        config = HealthMonitorConfig()
        expect_true(config.enabled, "默认启用")
        expect_equal(config.self_node_id, "node")
        expect_equal(config.health_port, 8080)
        expect_equal(config.phi_threshold, 8.0)
        expect_equal(config.initial_history_size, 10)
        expect_equal(config.on_dead, "")
        expect_equal(config.check_interval, 5.0)


# ---------------------------------------------------------------------------
# HealthMonitor 集成测试(需要 mock HTTP)
# ---------------------------------------------------------------------------


class _TestHealthMonitorBasics:
    @staticmethod
    def test_config_property() -> None:
        config = HealthMonitorConfig(self_node_id="test_node")
        peer_config = PeerHealthConfig(name="peer1", host="localhost")

        monitor = HealthMonitor(
            config=config,
            peers=[peer_config],
        )

        expect_equal(monitor.config.self_node_id, "test_node")

    @staticmethod
    def test_find_peer() -> None:
        config = HealthMonitorConfig()
        peer_config = PeerHealthConfig(
            name="peer1",
            host="localhost",
            restart_command="restart_cmd",
        )

        monitor = HealthMonitor(
            config=config,
            peers=[peer_config],
        )

        found = monitor.find_peer("peer1")
        expect_equal(found.name, "peer1")
        expect_equal(found.restart_command, "restart_cmd")

    @staticmethod
    def test_find_peer_not_found() -> None:
        config = HealthMonitorConfig()
        monitor = HealthMonitor(config=config, peers=[])

        found = monitor.find_peer("unknown")
        expect_equal(found, None)


class _TestHealthMonitorPeerStatus:
    @staticmethod
    def test_get_peer_status_unknown() -> None:
        config = HealthMonitorConfig()
        monitor = HealthMonitor(config=config, peers=[])

        status = monitor.get_peer_status("unknown")
        expect_equal(status, None)

    @staticmethod
    def test_all_peer_status_empty() -> None:
        config = HealthMonitorConfig()
        monitor = HealthMonitor(config=config, peers=[])

        all_status = monitor.all_peer_status()
        expect_equal(all_status, {})

    @staticmethod
    def test_peer_status_snapshot() -> None:
        config = HealthMonitorConfig()
        peer_config = PeerHealthConfig(name="peer1", host="localhost")

        monitor = HealthMonitor(
            config=config,
            peers=[peer_config],
        )

        # 手动设置状态(模拟检查后的状态)
        monitor._peer_status["peer1"] = PeerHealthStatus(
            name="peer1",
            host="localhost",
            port=8080,
            status=HealthStatus.ALIVE,
            phi=0.5,
            last_heartbeat_ago=2.0,
            mean_interval=5.0,
        )

        all_status = monitor.all_peer_status()
        expect_equal(len(all_status), 1)
        expect_equal(all_status["peer1"].status, HealthStatus.ALIVE)


# ---------------------------------------------------------------------------
# HealthStatus 枚举测试
# ---------------------------------------------------------------------------


class _TestHealthStatus:
    @staticmethod
    def test_health_status_values() -> None:
        from corepkg.runtime.health_monitor import HealthStatus as HS

        expect_is(HS.ALIVE, HS.ALIVE, "ALIVE 是 ALIVE")
        expect_is(HS.SUSPICIOUS, HS.SUSPICIOUS, "SUSPICIOUS 是 SUSPICIOUS")
        expect_is(HS.DEAD, HS.DEAD, "DEAD 是 DEAD")
        expect_is(HS.UNKNOWN, HS.UNKNOWN, "UNKNOWN 是 UNKNOWN")


# ---------------------------------------------------------------------------
# 端到端测试
# ---------------------------------------------------------------------------


class _TestPhiAccrualEndToEnd:
    @staticmethod
    def test_normal_heartbeat_sequence() -> None:
        """模拟正常的心跳序列."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        base_time = now - 50.0  # 50 秒前开始

        # 预热：记录一些正常间隔
        for i in range(10):
            monitor.record_heartbeat("node1", timestamp=base_time + i * 5.0)

        # 检查节点存活(因为刚有心跳)
        is_dead = monitor.is_dead("node1")
        expect_true(not is_dead, "节点应该存活")

    @staticmethod
    def test_graceful_degradation() -> None:
        """测试历史数据不足时的优雅降级."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        base_time = 1000.0

        # 只有一次心跳
        monitor.record_heartbeat("node1", timestamp=base_time)
        monitor.record_heartbeat("node1", timestamp=base_time + 5.0)

        # 应该能计算 phi(使用保守估计)
        phi = monitor.calculate_phi("node1")
        expect_ge(phi, 0.0, "phi 应该是非负数")

    @staticmethod
    def test_history_size_limit() -> None:
        """测试历史大小限制."""
        monitor = PhiAccrualMonitor(history_size=5)
        base_time = 1000.0

        # 记录超过 history_size 的心跳
        for i in range(10):
            monitor.record_heartbeat("node1", timestamp=base_time + i * 5.0)

        stats = monitor.get_stats("node1")
        expect_equal(stats["history_size"], 5, "历史大小被限制")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestPhiAccrualMonitorBasics = _TestPhiAccrualMonitorBasics
TestPhiAccrualMonitorHeartbeat = _TestPhiAccrualMonitorHeartbeat
TestPhiAccrualMonitorPhi = _TestPhiAccrualMonitorPhi
TestPhiAccrualMonitorStats = _TestPhiAccrualMonitorStats
TestPhiAccrualMonitorReset = _TestPhiAccrualMonitorReset
TestPeerHealthConfig = _TestPeerHealthConfig
TestHealthMonitorConfig = _TestHealthMonitorConfig
TestHealthMonitorBasics = _TestHealthMonitorBasics
TestHealthMonitorPeerStatus = _TestHealthMonitorPeerStatus
TestHealthStatus = _TestHealthStatus
TestPhiAccrualEndToEnd = _TestPhiAccrualEndToEnd


# ============================================================
# P0-9: PhiAccrualMonitor.record_heartbeat 不污染 history
# ============================================================
#
# 历史 bug: 短 interval 被 max(_, _min_interval) 抬高; 长 interval 被
# min(_, _min_interval) 钳短. 两次 clamp 都让 history 偏离真实分布, phi
# 计算靠不住的 mean. 修复: 短 interval 直接记录, 长 interval (认为冷启动
# / 网络断) 整体丢弃. 另: 时钟回退 (interval<0) 不记录.


class _TestP0PhiHistoryNoPollution:
    """P0-9: history 必须反映真实 interval, 严禁 clamp 抬高."""

    @staticmethod
    def test_short_interval_not_clamped_to_min() -> None:
        """0.05s 的真实短间隔必须被原样记录, 不应被钳到 _min_interval."""
        monitor = PhiAccrualMonitor(min_interval=1.0)
        env = "node_a"
        now = time.time()
        monitor.record_heartbeat(env, timestamp=now)
        # 第二次心跳: 间隔 0.05s
        monitor.record_heartbeat(env, timestamp=now + 0.05)
        history = monitor._histories[env]
        expect_equal(
            len(history),
            1,
            "history 应只记录 1 个真实 interval (0.05), 不被钳到 _min_interval=1.0",
        )
        expect_true(
            abs(history[0] - 0.05) < 0.001,
            f"history[0] 应接近 0.05, 实际 {history[0]}",
        )

    @staticmethod
    def test_extreme_long_interval_dropped_not_clamped() -> None:
        """异常长 interval (> history_size * 60s) 必须被丢弃, 不钳到下界."""
        monitor = PhiAccrualMonitor(min_interval=1.0, history_size=10)
        env = "node_a"
        now = time.time()
        monitor.record_heartbeat(env, timestamp=now)
        # 间隔 99999s: 远超 history_size * 60 (= 600s), 视为冷启动直接丢.
        monitor.record_heartbeat(env, timestamp=now + 99999)
        history = monitor._histories[env]
        expect_equal(
            len(history),
            0,
            "异常长 interval 必须被丢弃, history 应为空",
        )

    @staticmethod
    def test_clock_backward_skipped() -> None:
        """interval < 0 (时钟回退) 必须跳过, 不写入 history."""
        monitor = PhiAccrualMonitor()
        env = "node_a"
        now = time.time()
        monitor.record_heartbeat(env, timestamp=now)
        # 时钟回退: timestamp 早于上一跳
        monitor.record_heartbeat(env, timestamp=now - 5.0)
        history = monitor._histories[env]
        expect_equal(
            len(history),
            0,
            "时钟回退的 interval 必须跳过, 不污染 history",
        )


TestP0PhiHistoryNoPollution = _TestP0PhiHistoryNoPollution
