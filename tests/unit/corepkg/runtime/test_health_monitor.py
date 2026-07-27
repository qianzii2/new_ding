# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康监控模块单元测试:Phi Accrual + HealthMonitor."""

from __future__ import annotations

import time

import aiohttp
import pytest

from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    HealthStatus,
    PeerHealthConfig,
    PeerHealthStatus,
    PhiAccrualMonitor,
    create_health_monitor_from_config,
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_in,
    expect_none,
    expect_not_none,
    expect_true,
)

# ============================================================
# PhiAccrualMonitor 测试
# ============================================================


class TestPhiAccrualMonitor:
    """Phi Accrual 故障检测器核心算法测试."""

    @staticmethod
    def test_initial_phi_is_zero_for_unknown_node() -> None:
        """未知节点的 φ 值为 0."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        expect_equal(
            monitor.calculate_phi("unknown"),
            pytest.approx(0.0),
            'monitor.calculate_phi("unknown") == pytest.approx(0.0)',
        )

    @staticmethod
    def test_is_dead_false_for_unknown_node() -> None:
        """未知节点不会被判定为死亡."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        expect_false(monitor.is_dead("unknown"), "未知节点不应判定为死亡")

    @staticmethod
    def test_phi_increases_after_heartbeat() -> None:
        """记录心跳后,φ 值从 0 开始增长."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("peer_1")

        # 刚记录的心跳,φ 应该很低
        phi = monitor.calculate_phi("peer_1")
        expect_true(phi >= 0.0, "心跳后的 phi 不应为负")

    @staticmethod
    def test_phi_increases_over_time() -> None:
        """随着时间推移,φ 值应该增长."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("peer_1")

        # 立即计算,φ 应该很低
        phi_immediate = monitor.calculate_phi("peer_1")

        # 等待一段时间
        time.sleep(0.1)

        # φ 应该增加
        phi_later = monitor.calculate_phi("peer_1")
        expect_true(phi_later > phi_immediate, "phi 应随时间增长")

    @staticmethod
    def test_phi_increases_with_irregular_intervals() -> None:
        """不规律的心跳间隔会增加 φ 增长速率."""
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
        expect_true(phi_delayed > phi_normal, "延迟后 phi 应增长")

    @staticmethod
    def test_regular_heartbeats_keep_phi_low() -> None:
        """规律的心跳保持 φ 值较低."""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 快速记录多个心跳
        for _ in range(10):
            monitor.record_heartbeat("peer_1")

        # φ 应该保持在较低水平
        phi = monitor.calculate_phi("peer_1")
        max_regular_phi = 2.0
        expect_true(phi < max_regular_phi, "规律心跳应保持较低 phi")

    @staticmethod
    def test_is_dead_triggers_after_threshold() -> None:
        """φ 超过阈值后判定为死亡."""
        monitor = PhiAccrualMonitor(threshold=0.3)  # 低阈值便于测试

        # 记录几个心跳建立历史
        for _ in range(5):
            monitor.record_heartbeat("peer_1")
            time.sleep(0.02)

        # 立即检查,不应该死亡
        expect_false(monitor.is_dead("peer_1"), "刚建立历史的节点不应死亡")

        # 等待足够长时间让 φ 超过阈值
        time.sleep(1.5)

        # 现在应该判定为死亡
        expect_true(monitor.is_dead("peer_1"), "超过阈值的节点应判定为死亡")

    @staticmethod
    def test_heartbeat_resets_phi() -> None:
        """新心跳重置 φ 增长."""
        monitor = PhiAccrualMonitor(threshold=2.0)

        # 记录心跳并等待
        monitor.record_heartbeat("peer_1")
        time.sleep(1.0)

        # φ 应该较高
        phi_before = monitor.calculate_phi("peer_1")
        # phi_before 应该 > 0,因为距离上次心跳已经有一定时间
        expect_true(phi_before > 0, "等待后 phi 应大于零")

        # 新心跳重置
        monitor.record_heartbeat("peer_1")

        # φ 应该降低(回到接近 0)
        phi_after = monitor.calculate_phi("peer_1")
        expect_true(phi_after < phi_before, "新心跳应降低 phi")

    @staticmethod
    def test_get_stats() -> None:
        """获取节点统计信息."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        monitor.record_heartbeat("peer_1")

        stats = monitor.get_stats("peer_1")
        expect_equal(stats["node_id"], "peer_1", 'stats["node_id"] == "peer_1"')
        expect_in("phi", stats, '"phi" in stats')
        expect_in("is_dead", stats, '"is_dead" in stats')
        expect_in("last_heartbeat_ago", stats, '"last_heartbeat_ago" in stats')
        expect_in("history_size", stats, '"history_size" in stats')

    @staticmethod
    def test_reset_clears_history() -> None:
        """重置清空历史数据."""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 记录心跳
        monitor.record_heartbeat("peer_1")
        expect_true(monitor.calculate_phi("peer_1") >= 0.0, "记录后 phi 不应为负")

        # 重置
        monitor.reset("peer_1")

        # 再次查询应该返回 0
        expect_equal(
            monitor.calculate_phi("peer_1"),
            pytest.approx(0.0),
            'monitor.calculate_phi("peer_1") == pytest.approx(0.0)',
        )

    @staticmethod
    def test_reset_all() -> None:
        """重置所有节点."""
        monitor = PhiAccrualMonitor(threshold=8.0)

        # 记录多个节点
        monitor.record_heartbeat("peer_1")
        monitor.record_heartbeat("peer_2")

        # 重置所有
        monitor.reset()

        expect_equal(
            monitor.calculate_phi("peer_1"),
            pytest.approx(0.0),
            'monitor.calculate_phi("peer_1") == pytest.approx(0.0)',
        )
        expect_equal(
            monitor.calculate_phi("peer_2"),
            pytest.approx(0.0),
            'monitor.calculate_phi("peer_2") == pytest.approx(0.0)',
        )

    @staticmethod
    def test_custom_threshold() -> None:
        """自定义阈值."""
        monitor_low = PhiAccrualMonitor(threshold=2.0)
        monitor_high = PhiAccrualMonitor(threshold=10.0)

        expect_equal(
            monitor_low.threshold, pytest.approx(2.0), "monitor_low.threshold == pytest.approx(2.0)"
        )
        expect_equal(
            monitor_high.threshold,
            pytest.approx(10.0),
            "monitor_high.threshold == pytest.approx(10.0)",
        )


# ============================================================
# HealthMonitorConfig 测试
# ============================================================


class TestHealthMonitorConfig:
    """健康监控配置测试."""

    @staticmethod
    def test_default_values() -> None:
        """默认配置值."""
        config = HealthMonitorConfig()
        expect_true(config.enabled, "健康监控默认启用")
        expect_equal(config.self_node_id, "node", 'config.self_node_id == "node"')
        expect_equal(config.health_port, 8080, "config.health_port == 8080")
        expect_equal(
            config.phi_threshold, pytest.approx(8.0), "config.phi_threshold == pytest.approx(8.0)"
        )
        expect_equal(
            config.check_interval, pytest.approx(5.0), "config.check_interval == pytest.approx(5.0)"
        )

    @staticmethod
    def test_custom_values() -> None:
        """自定义配置值."""
        config = HealthMonitorConfig(
            enabled=True,
            self_node_id="middleware",
            health_port=8081,
            phi_threshold=10.0,
            check_interval=10.0,
        )
        expect_equal(config.self_node_id, "middleware", 'config.self_node_id == "middleware"')
        expect_equal(config.health_port, 8081, "config.health_port == 8081")
        expect_equal(
            config.phi_threshold, pytest.approx(10.0), "config.phi_threshold == pytest.approx(10.0)"
        )
        expect_equal(
            config.check_interval,
            pytest.approx(10.0),
            "config.check_interval == pytest.approx(10.0)",
        )


# ============================================================
# PeerHealthConfig 测试
# ============================================================


class TestPeerHealthConfig:
    """对端健康检查配置测试."""

    @staticmethod
    def test_default_values() -> None:
        """默认配置值."""
        config = PeerHealthConfig(
            name="erp_primary",
            host="192.168.1.101",
        )
        expect_equal(config.name, "erp_primary", 'config.name == "erp_primary"')
        expect_equal(config.host, "192.168.1.101", 'config.host == "192.168.1.101"')
        expect_equal(config.health_port, 8080, "config.health_port == 8080")
        expect_true(not config.restart_command, "not config.restart_command")

    @staticmethod
    def test_custom_values() -> None:
        """自定义配置值."""
        config = PeerHealthConfig(
            name="erp_backup",
            host="192.168.1.102",
            health_port=9090,
            restart_command="systemctl restart erp",
            check_interval=10.0,
        )
        expect_equal(config.health_port, 9090, "config.health_port == 9090")
        expect_in("restart", config.restart_command, '"restart" in config.restart_command')


# ============================================================
# PeerHealthStatus 测试
# ============================================================


class TestPeerHealthStatus:
    """对端健康状态测试."""

    @staticmethod
    def test_create_status() -> None:
        """创建健康状态."""
        status = PeerHealthStatus(
            name="peer_1",
            host="192.168.1.100",
            port=8080,
            status=HealthStatus.ALIVE,
            phi=0.5,
            last_heartbeat_ago=1.0,
            mean_interval=5.0,
        )
        expect_equal(status.name, "peer_1", 'status.name == "peer_1"')
        expect_equal(status.status, HealthStatus.ALIVE, "status.status == HealthStatus.ALIVE")
        expect_equal(status.phi, pytest.approx(0.5), "status.phi == pytest.approx(0.5)")


# ============================================================
# HealthStatus 枚举测试
# ============================================================


class TestHealthStatus:
    """健康状态枚举测试."""

    @staticmethod
    def test_status_values() -> None:
        """状态枚举值."""
        expect_not_none(HealthStatus.ALIVE, "ALIVE 状态应存在")
        expect_not_none(HealthStatus.SUSPICIOUS, "SUSPICIOUS 状态应存在")
        expect_not_none(HealthStatus.DEAD, "DEAD 状态应存在")
        expect_not_none(HealthStatus.UNKNOWN, "UNKNOWN 状态应存在")

    @staticmethod
    def test_status_in_status_object() -> None:
        """状态在对象中正确使用."""
        status = PeerHealthStatus(
            name="test",
            host="localhost",
            port=8080,
            status=HealthStatus.DEAD,
            phi=10.0,
            last_heartbeat_ago=None,
            mean_interval=None,
        )
        expect_equal(status.status, HealthStatus.DEAD, "status.status == HealthStatus.DEAD")


# ============================================================
# create_health_monitor_from_config 测试
# ============================================================


class TestCreateHealthMonitorFromConfig:
    """便捷构造器测试."""

    @staticmethod
    def test_creates_monitor() -> None:
        """从配置创建监控器."""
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

        expect_not_none(monitor, "配置应创建健康监控器")
        expect_equal(
            monitor.config.self_node_id, "test_node", 'monitor.config.self_node_id == "test_node"'
        )
        expect_equal(monitor.config.health_port, 8081, "monitor.config.health_port == 8081")


# ============================================================
# HealthMonitor 生命周期测试
# ============================================================


class TestHealthMonitorLifecycle:
    """HealthMonitor 生命周期测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_start_and_stop() -> None:
        """启动和停止."""
        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=18081,
            phi_threshold=8.0,
            check_interval=1.0,
        )
        peers = []

        monitor = HealthMonitor(config=config, peers=peers)

        await monitor.start()
        expect_true(vars(monitor)["_running"], "启动后监控器应处于运行状态")

        await monitor.stop()
        expect_false(vars(monitor)["_running"], "停止后监控器不应处于运行状态")

    @staticmethod
    @pytest.mark.asyncio
    async def test_disabled_monitor_does_not_start() -> None:
        """禁用的监控器不启动."""
        config = HealthMonitorConfig(
            enabled=False,
            self_node_id="test",
        )
        monitor = HealthMonitor(config=config, peers=[])

        await monitor.start()
        expect_false(vars(monitor)["_running"], "禁用的监控器不应启动")
        expect_none(vars(monitor)["_check_task"], "检查任务不应创建")
        expect_none(vars(monitor)["_server_task"], "服务任务不应创建")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_peer_status() -> None:
        """获取对端状态."""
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
        expect_none(monitor.get_peer_status("peer_1"), 'monitor.get_peer_status("peer_1") is None')
        expect_none(
            monitor.get_peer_status("unknown"), 'monitor.get_peer_status("unknown") is None'
        )

        # all_peer_status 应该返回空字典
        expect_equal(len(monitor.all_peer_status()), 0, "len(monitor.all_peer_status()) == 0")

    @staticmethod
    @pytest.mark.asyncio
    async def test_stop_when_not_started() -> None:
        """未启动就停止不会出错."""
        config = HealthMonitorConfig(self_node_id="test")
        monitor = HealthMonitor(config=config, peers=[])

        # 未启动就停止
        await monitor.stop()

        # 应该没有任务
        expect_none(vars(monitor)["_check_task"], "检查任务不应存在")
        expect_none(vars(monitor)["_server_task"], "服务任务不应存在")


# ============================================================
# 集成测试
# ============================================================


class TestHealthMonitorIntegration:
    """健康监控集成测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_monitor_with_peer() -> None:
        """带对端的监控器 - 检查是否能正常初始化."""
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
        expect_true(vars(monitor)["_running"], "监控器应处于运行状态")
        expect_not_none(vars(monitor)["_check_task"], "检查任务应已创建")

        await monitor.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_on_dead_callback_triggered() -> None:
        """测试死亡回调会被触发(通过直接调用内部方法)."""
        dead_calls: list[tuple[str, str]] = []

        def on_dead(name: str, host: str) -> None:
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
        handle_peer_dead = vars(type(monitor))["_handle_peer_dead"].__get__(monitor, type(monitor))
        await handle_peer_dead(peer_config)

        # 验证回调被触发
        expect_equal(len(dead_calls), 1, "len(dead_calls) == 1")
        expect_equal(
            dead_calls[0], ("test_peer", "127.0.0.1"), 'dead_calls[0] == ("test_peer", "127.0.0.1")'
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_http_endpoint_accessible() -> None:
        """测试 HTTP 端点可访问(如果有 aiohttp.web)."""
        config = HealthMonitorConfig(
            self_node_id="test_http",
            health_port=18086,
            phi_threshold=8.0,
            check_interval=60.0,  # 很长,避免检查循环干扰
        )

        monitor = HealthMonitor(config=config, peers=[])
        await monitor.start()

        try:
            async with (
                aiohttp.ClientSession() as session,
                session.get(
                    f"http://127.0.0.1:{config.health_port}/health",
                ) as resp,
            ):
                expect_equal(resp.status, 200, "resp.status == 200")
                text = await resp.text()
                expect_equal(text, "OK", 'text == "OK"')
        finally:
            await monitor.stop()


# ============================================================
# /health/ready lifecycle 探测测试
# ============================================================


class TestHealthEndpointLifecycle:
    """三个健康端点按 AppLifecycle 返回正确状态码.

    验证:
    - /health/live: 恒返 200（只要事件循环能响应）
    - /health/ready: READY 时 200, 其余状态（STARTING/STOPPING/STOPPED）503
    - /health: JSON 含 lifecycle 字段
    - lifecycle_getter 为 None 时（向后兼容）: 所有端点恒返 200
    """

    @staticmethod
    @pytest.mark.asyncio
    async def test_health_live_always_200(unused_tcp_port_factory) -> None:
        """/health/live 不管什么 lifecycle 都应返回 200."""
        from enum import Enum, auto

        from corepkg.runtime.health_monitor import HealthMonitor, HealthMonitorConfig

        class FakeLifecycle(Enum):
            STARTING = auto()
            READY = auto()
            STOPPING = auto()
            STOPPED = auto()

        for lc in FakeLifecycle:
            config = HealthMonitorConfig(
                self_node_id="test",
                health_port=unused_tcp_port_factory(),
            )
            monitor = HealthMonitor(
                config=config,
                peers=[],
                lifecycle_getter=lambda lc=lc: lc,
            )
            await monitor.start()
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"http://127.0.0.1:{config.health_port}/health/live",
                    ) as resp:
                        expect_equal(
                            resp.status, 200,
                            f"/health/live 返回 200 (lifecycle={lc.name})",
                        )
            finally:
                await monitor.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_health_ready_503_when_not_ready(unused_tcp_port_factory) -> None:
        """/health/ready 在非 READY 状态时返回 503."""
        from enum import Enum, auto

        from corepkg.runtime.health_monitor import HealthMonitor, HealthMonitorConfig

        class FakeLifecycle(Enum):
            STARTING = auto()
            READY = auto()
            STOPPING = auto()
            STOPPED = auto()

        non_ready = {FakeLifecycle.STARTING, FakeLifecycle.STOPPING, FakeLifecycle.STOPPED}
        for lc in non_ready:
            config = HealthMonitorConfig(
                self_node_id="test",
                health_port=unused_tcp_port_factory(),
            )
            monitor = HealthMonitor(
                config=config,
                peers=[],
                lifecycle_getter=lambda lc=lc: lc,
            )
            await monitor.start()
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.get(
                        f"http://127.0.0.1:{config.health_port}/health/ready",
                    ) as resp:
                        expect_equal(
                            resp.status, 503,
                            f"/health/ready 返回 503 (lifecycle={lc.name})",
                        )
            finally:
                await monitor.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_health_ready_200_when_ready(unused_tcp_port_factory) -> None:
        """/health/ready 在 READY 状态时返回 200."""
        from enum import Enum, auto

        from corepkg.runtime.health_monitor import HealthMonitor, HealthMonitorConfig

        class FakeLifecycle(Enum):
            READY = auto()

        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=unused_tcp_port_factory(),
        )
        monitor = HealthMonitor(
            config=config,
            peers=[],
            lifecycle_getter=lambda: FakeLifecycle.READY,
        )
        await monitor.start()
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://127.0.0.1:{config.health_port}/health/ready",
                ) as resp:
                    expect_equal(resp.status, 200, "/health/ready 返回 200 (lifecycle=READY)")
        finally:
            await monitor.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_health_endpoint_no_lifecycle_getter_backward_compat(
        unused_tcp_port_factory,
    ) -> None:
        """lifecycle_getter=None 时所有端点恒返 200（向后兼容）."""
        from corepkg.runtime.health_monitor import HealthMonitor, HealthMonitorConfig

        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=unused_tcp_port_factory(),
        )
        monitor = HealthMonitor(config=config, peers=[])  # 不传 lifecycle_getter
        await monitor.start()
        try:
            async with aiohttp.ClientSession() as session:
                for path in ("/health/live", "/health/ready", "/health"):
                    async with session.get(
                        f"http://127.0.0.1:{config.health_port}{path}",
                    ) as resp:
                        expect_equal(
                            resp.status, 200,
                            f"{path} 返回 200 (无 lifecycle_getter)",
                        )
        finally:
            await monitor.stop()

    @staticmethod
    @pytest.mark.asyncio
    async def test_health_endpoint_returns_json_with_lifecycle(
        unused_tcp_port_factory,
    ) -> None:
        """/health 返回的 JSON 包含 lifecycle 字段."""
        from enum import Enum, auto

        from corepkg.runtime.health_monitor import HealthMonitor, HealthMonitorConfig

        class FakeLifecycle(Enum):
            READY = auto()

        config = HealthMonitorConfig(
            self_node_id="test",
            health_port=unused_tcp_port_factory(),
        )
        monitor = HealthMonitor(
            config=config,
            peers=[],
            lifecycle_getter=lambda: FakeLifecycle.READY,
        )
        await monitor.start()
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"http://127.0.0.1:{config.health_port}/health",
                ) as resp:
                    expect_equal(resp.status, 200)
                    body = await resp.json()
                    expect_in("lifecycle", body, 'body 包含 "lifecycle" 字段')
                    expect_equal(body["lifecycle"], "READY")
        finally:
            await monitor.stop()


__all__ = [
    "TestCreateHealthMonitorFromConfig",
    "TestHealthEndpointLifecycle",
    "TestHealthMonitorConfig",
    "TestHealthMonitorIntegration",
    "TestHealthMonitorLifecycle",
    "TestHealthStatus",
    "TestPeerHealthConfig",
    "TestPeerHealthStatus",
    "TestPhiAccrualMonitor",
]
