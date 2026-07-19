"""健康监控模块单元测试:Phi Accrual + HealthMonitor"""

from __future__ import annotations

import asyncio
import time

import pytest

from corepkg.runtime.health_monitor import (
    PhiAccrualMonitor,
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
    PeerHealthStatus,
    HealthStatus,
    create_health_monitor_from_config,
)


# ============================================================
# PhiAccrualMonitor 测试
# ============================================================

class TestPhiAccrualMonitor:
    """Phi Accrual 故障检测器核心算法测试"""

    def test_initial_phi_is_zero_for_unknown_node(self) -> None:
        """未知节点的 φ 值为 0"""
        monitor = PhiAccrualMonitor(threshold=8.0)
        assert monitor.calculate_phi("unknown") == 0.0

    def test_is_dead_false_for_unknown_node(self) -> None:
        """未知节点不会被判定为死亡"""
        monitor = PhiAccrualMonitor(threshold=8.0)
        assert monitor.is_dead("unknown") is False

    def test_phi_increases_after_heartbeat(self) -> None:
        """记录心跳后，φ 值从 0 开始增长"""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("peer_1")

        # 刚记录的心跳，φ 应该很低
        phi = monitor.calculate_phi("peer_1")
        assert phi >= 0.0

    def test_phi_increases_over_time(self) -> None:
        """随着时间推移，φ 值应该增长"""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("peer_1")

        # 立即计算，φ 应该很低
        phi_immediate = monitor.calculate_phi("peer_1")

        # 等待一段时间
        time.sleep(0.1)

        # φ 应该增加
        phi_later = monitor.calculate_phi("peer_1")
        assert phi_later > phi_immediate

    def test_phi_increases_with_irregular_intervals(self) -> None:
        """不规律的心跳间隔会增加 φ 增长速率"""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 正常间隔记录一些心跳
        for _ in range(5):
            monitor.record_heartbeat("peer_1")
            time.sleep(0.05)

        # 记录后立即计算 φ
        monitor.record_heartbeat("peer_1")
        phi_normal = monitor.calculate_phi("peer_1")

        # 等待一个心跳间隔
        time.sleep(0.2)

        phi_delayed = monitor.calculate_phi("peer_1")
        assert phi_delayed > phi_normal

    def test_regular_heartbeats_keep_phi_low(self) -> None:
        """规律的心跳保持 φ 值较低"""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 快速记录多个心跳
        for _ in range(10):
            monitor.record_heartbeat("peer_1")

        # φ 应该保持在较低水平
        phi = monitor.calculate_phi("peer_1")
        assert phi < 2.0

    def test_is_dead_triggers_after_threshold(self) -> None:
        """φ 超过阈值后判定为死亡"""
        monitor = PhiAccrualMonitor(threshold=0.3)  # 低阈值便于测试

        # 记录几个心跳建立历史
        for _ in range(5):
            monitor.record_heartbeat("peer_1")
            time.sleep(0.02)

        # 立即检查，不应该死亡
        assert monitor.is_dead("peer_1") is False

        # 等待足够长时间让 φ 超过阈值
        time.sleep(1.5)

        # 现在应该判定为死亡
        assert monitor.is_dead("peer_1") is True

    def test_heartbeat_resets_phi(self) -> None:
        """新心跳重置 φ 增长"""
        monitor = PhiAccrualMonitor(threshold=2.0)

        # 记录心跳并等待
        monitor.record_heartbeat("peer_1")
        time.sleep(1.0)

        # φ 应该较高
        phi_before = monitor.calculate_phi("peer_1")
        # phi_before 应该 > 0，因为距离上次心跳已经有一定时间
        assert phi_before > 0

        # 新心跳重置
        monitor.record_heartbeat("peer_1")

        # φ 应该降低（回到接近 0）
        phi_after = monitor.calculate_phi("peer_1")
        assert phi_after < phi_before

    def test_get_stats(self) -> None:
        """获取节点统计信息"""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("peer_1")

        stats = monitor.get_stats("peer_1")
        assert stats["node_id"] == "peer_1"
        assert "phi" in stats
        assert "is_dead" in stats
        assert "last_heartbeat_ago" in stats
        assert "history_size" in stats

    def test_reset_clears_history(self) -> None:
        """重置清空历史数据"""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 记录心跳
        monitor.record_heartbeat("peer_1")
        assert monitor.calculate_phi("peer_1") >= 0.0

        # 重置
        monitor.reset("peer_1")

        # 再次查询应该返回 0
        assert monitor.calculate_phi("peer_1") == 0.0

    def test_reset_all(self) -> None:
        """重置所有节点"""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 记录多个节点
        monitor.record_heartbeat("peer_1")
        monitor.record_heartbeat("peer_2")

        # 重置所有
        monitor.reset()

        assert monitor.calculate_phi("peer_1") == 0.0
        assert monitor.calculate_phi("peer_2") == 0.0

    def test_custom_threshold(self) -> None:
        """自定义阈值"""
        monitor_low = PhiAccrualMonitor(threshold=2.0)
        monitor_high = PhiAccrualMonitor(threshold=10.0)

        assert monitor_low.threshold == 2.0
        assert monitor_high.threshold == 10.0


# ============================================================
# HealthMonitorConfig 测试
# ============================================================

class TestHealthMonitorConfig:
    """健康监控配置测试"""

    def test_default_values(self) -> None:
        """默认配置值"""
        config = HealthMonitorConfig()
        assert config.enabled is True
        assert config.self_node_id == "node"
        assert config.health_port == 8080
        assert config.phi_threshold == 8.0
        assert config.check_interval == 5.0

    def test_custom_values(self) -> None:
        """自定义配置值"""
        config = HealthMonitorConfig(
            enabled=True,
            self_node_id="middleware",
            health_port=8081,
            phi_threshold=10.0,
            check_interval=10.0,
        )
        assert config.self_node_id == "middleware"
        assert config.health_port == 8081
        assert config.phi_threshold == 10.0
        assert config.check_interval == 10.0


# ============================================================
# PeerHealthConfig 测试
# ============================================================

class TestPeerHealthConfig:
    """对端健康检查配置测试"""

    def test_default_values(self) -> None:
        """默认配置值"""
        config = PeerHealthConfig(
            name="erp_primary",
            host="192.168.1.101",
        )
        assert config.name == "erp_primary"
        assert config.host == "192.168.1.101"
        assert config.health_port == 8080
        assert config.restart_command == ""

    def test_custom_values(self) -> None:
        """自定义配置值"""
        config = PeerHealthConfig(
            name="erp_backup",
            host="192.168.1.102",
            health_port=9090,
            restart_command="systemctl restart erp",
            check_interval=10.0,
        )
        assert config.health_port == 9090
        assert "restart" in config.restart_command


# ============================================================
# PeerHealthStatus 测试
# ============================================================

class TestPeerHealthStatus:
    """对端健康状态测试"""

    def test_create_status(self) -> None:
        """创建健康状态"""
        status = PeerHealthStatus(
            name="peer_1",
            host="192.168.1.100",
            port=8080,
            status=HealthStatus.ALIVE,
            phi=0.5,
            last_heartbeat_ago=1.0,
            mean_interval=5.0,
        )
        assert status.name == "peer_1"
        assert status.status == HealthStatus.ALIVE
        assert status.phi == 0.5


# ============================================================
# HealthStatus 枚举测试
# ============================================================

class TestHealthStatus:
    """健康状态枚举测试"""

    def test_status_values(self) -> None:
        """状态枚举值"""
        assert HealthStatus.ALIVE is not None
        assert HealthStatus.SUSPICIOUS is not None
        assert HealthStatus.DEAD is not None
        assert HealthStatus.UNKNOWN is not None

    def test_status_in_status_object(self) -> None:
        """状态在对象中正确使用"""
        status = PeerHealthStatus(
            name="test",
            host="localhost",
            port=8080,
            status=HealthStatus.DEAD,
            phi=10.0,
            last_heartbeat_ago=None,
            mean_interval=None,
        )
        assert status.status == HealthStatus.DEAD


# ============================================================
# create_health_monitor_from_config 测试
# ============================================================

class TestCreateHealthMonitorFromConfig:
    """便捷构造器测试"""

    def test_creates_monitor(self) -> None:
        """从配置创建监控器"""
        config = HealthMonitorConfig(
            self_node_id="test_node",
            health_port=8081,
            phi_threshold=8.0,
        )
        peers = [
            PeerHealthConfig(
                name="peer_1",
                host="localhost",
                health_port=8080,
            ),
        ]

        monitor = create_health_monitor_from_config(config, peers)

        assert monitor is not None
        assert monitor.config.self_node_id == "test_node"
        assert monitor.config.health_port == 8081


# ============================================================
# HealthMonitor 生命周期测试
# ============================================================

class TestHealthMonitorLifecycle:
    """HealthMonitor 生命周期测试"""

    @pytest.mark.asyncio
    async def test_start_and_stop(self) -> None:
        """启动和停止"""
        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=18081,
            phi_threshold=8.0,
            check_interval=1.0,
        )
        peers = []

        monitor = HealthMonitor(config=config, peers=peers)

        await monitor.start()
        assert monitor._running is True

        await monitor.stop()
        assert monitor._running is False

    @pytest.mark.asyncio
    async def test_disabled_monitor_does_not_start(self) -> None:
        """禁用的监控器不启动"""
        config = HealthMonitorConfig(
            enabled=False,
            self_node_id="test",
        )
        monitor = HealthMonitor(config=config, peers=[])

        await monitor.start()
        assert monitor._running is False
        assert monitor._check_task is None
        assert monitor._server_task is None

    @pytest.mark.asyncio
    async def test_get_peer_status(self) -> None:
        """获取对端状态"""
        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=18082,
            phi_threshold=8.0,
            check_interval=1.0,
        )
        peers = [
            PeerHealthConfig(
                name="peer_1",
                host="localhost",
                health_port=8080,
            ),
        ]

        monitor = HealthMonitor(config=config, peers=peers)

        # 未检查前应该没有状态
        assert monitor.get_peer_status("peer_1") is None
        assert monitor.get_peer_status("unknown") is None

        # all_peer_status 应该返回空字典
        assert len(monitor.all_peer_status()) == 0

    @pytest.mark.asyncio
    async def test_stop_when_not_started(self) -> None:
        """未启动就停止不会出错"""
        config = HealthMonitorConfig(self_node_id="test")
        monitor = HealthMonitor(config=config, peers=[])

        # 未启动就停止
        await monitor.stop()

        # 应该没有任务
        assert monitor._check_task is None
        assert monitor._server_task is None


# ============================================================
# 集成测试
# ============================================================

class TestHealthMonitorIntegration:
    """健康监控集成测试"""

    @pytest.mark.asyncio
    async def test_monitor_with_peer(self) -> None:
        """带对端的监控器 - 检查是否能正常初始化"""
        config = HealthMonitorConfig(
            self_node_id="test_node",
            health_port=18083,
            phi_threshold=8.0,
            check_interval=1.0,
        )
        peers = [
            PeerHealthConfig(
                name="erp_primary",
                host="127.0.0.1",
                health_port=19999,  # 不存在的端口
                restart_command="echo 'restart erp'",
            ),
        ]

        monitor = HealthMonitor(config=config, peers=peers)

        await monitor.start()

        # 检查循环应该在运行
        assert monitor._running is True
        assert monitor._check_task is not None

        await monitor.stop()

    @pytest.mark.asyncio
    async def test_on_dead_callback_triggered(self) -> None:
        """测试死亡回调会被触发（通过直接调用内部方法）"""
        dead_calls: list[tuple[str, str]] = []

        async def on_dead(name: str, host: str) -> None:
            dead_calls.append((name, host))

        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=18085,
            phi_threshold=8.0,
            check_interval=10.0,  # 较长间隔避免测试期间触发
        )
        peers = [
            PeerHealthConfig(
                name="test_peer",
                host="127.0.0.1",
                health_port=19997,
                restart_command="echo test",
            ),
        ]

        monitor = HealthMonitor(
            config=config,
            peers=peers,
            on_dead=on_dead,
        )

        # 直接调用内部方法模拟死亡检测
        peer_config = peers[0]
        await monitor._handle_peer_dead(peer_config)

        # 验证回调被触发
        assert len(dead_calls) == 1
        assert dead_calls[0] == ("test_peer", "127.0.0.1")

    @pytest.mark.asyncio
    async def test_http_endpoint_accessible(self) -> None:
        """测试 HTTP 端点可访问（如果有 aiohttp.web）"""
        import aiohttp
        from aiohttp import web

        config = HealthMonitorConfig(
            self_node_id="test_http",
            health_port=18086,
            phi_threshold=8.0,
            check_interval=60.0,  # 很长，避免检查循环干扰
        )

        monitor = HealthMonitor(config=config, peers=[])
        await monitor.start()

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{config.health_port}/health") as resp:
                    assert resp.status == 200
                    text = await resp.text()
                    assert text == "OK"
        finally:
            await monitor.stop()


__all__ = [
    "TestPhiAccrualMonitor",
    "TestHealthMonitorConfig",
    "TestPeerHealthConfig",
    "TestPeerHealthStatus",
    "TestHealthStatus",
    "TestCreateHealthMonitorFromConfig",
    "TestHealthMonitorLifecycle",
    "TestHealthMonitorIntegration",
]
