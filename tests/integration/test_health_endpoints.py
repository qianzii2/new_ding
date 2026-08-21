# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""集成测试: HealthMonitor HTTP 端点分层语义.

验证 K8s 三层探针语义:
- /health/live: 进程存活 — 200
- /health/ready: 依赖就绪 — 200/503
- /health: JSON 摘要

测试原则:
- 集成测试优先: 启动真实 HealthMonitor HTTP 服务器
- 暗场景: 就绪状态变化、未就绪返回 503
- 非确定性控制: 使用固定端口、固定配置
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import aiohttp
import pytest

from corepkg.runtime.health_monitor import (
    HealthMonitor,
    HealthMonitorConfig,
    PeerHealthConfig,
)


@dataclass
class _MutableLifecycle:
    """可变的 lifecycle 容器，用于测试 /health/ready 状态切换."""
    name: str = "READY"


# 测试用固定端口，避免与生产端口冲突
_TEST_PORT = 19876


@pytest.fixture
async def health_monitor():
    """创建并启动 HealthMonitor（含 HTTP 服务器），teardown 时停止."""
    config = HealthMonitorConfig(
        enabled=True,
        self_node_id="test-node",
        health_port=_TEST_PORT,
        phi_threshold=8.0,
        check_interval=60.0,
    )
    monitor = HealthMonitor(config=config, peers=[])
    await monitor.start()
    await asyncio.sleep(0.15)
    yield monitor
    await monitor.stop()
    await asyncio.sleep(0.05)


@pytest.fixture
async def health_monitor_with_lifecycle():
    """创建 HealthMonitor，注入 lifecycle_getter 用于 /health/ready 测试."""
    lifecycle = _MutableLifecycle(name="READY")

    def _get_lifecycle():
        return lifecycle

    config = HealthMonitorConfig(
        enabled=True,
        self_node_id="test-node",
        health_port=_TEST_PORT,
        phi_threshold=8.0,
        check_interval=60.0,
    )
    monitor = HealthMonitor(
        config=config,
        peers=[],
        lifecycle_getter=_get_lifecycle,
    )
    await monitor.start()
    await asyncio.sleep(0.15)
    yield monitor, lifecycle
    await monitor.stop()
    await asyncio.sleep(0.05)


class TestHealthEndpoints:
    """HealthMonitor HTTP 端点分层语义测试."""

    @pytest.mark.asyncio
    async def test_live_returns_200(self, health_monitor: HealthMonitor):
        """/health/live: 进程存活 200."""
        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health/live",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 200
            body = await resp.text()
            assert body == "OK"

    @pytest.mark.asyncio
    async def test_ready_returns_200_when_ready(self, health_monitor_with_lifecycle):
        """/health/ready: READY 状态返回 200."""
        _monitor, _lifecycle = health_monitor_with_lifecycle
        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health/ready",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 200
            body = await resp.text()
            assert body == "OK"

    @pytest.mark.asyncio
    async def test_ready_returns_503_when_not_ready(self, health_monitor_with_lifecycle):
        """/health/ready: STOPPING 状态返回 503 — 排除证据."""
        _monitor, lifecycle = health_monitor_with_lifecycle
        lifecycle.name = "STOPPING"

        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health/ready",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 503, (
                "STOPPING 时 /health/ready 应返回 503"
            )
            body = await resp.text()
            assert "STOPPING" in body, (
                f"响应体应包含状态名, 实际: {body!r}"
            )

    @pytest.mark.asyncio
    async def test_ready_returns_503_when_starting(self, health_monitor_with_lifecycle):
        """/health/ready: STARTING 状态返回 503."""
        _monitor, lifecycle = health_monitor_with_lifecycle
        lifecycle.name = "STARTING"

        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health/ready",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 503, (
                "STARTING 时 /health/ready 应返回 503"
            )

    @pytest.mark.asyncio
    async def test_health_returns_json_summary(self, health_monitor: HealthMonitor):
        """/health: 返回 JSON 摘要，含 lifecycle 和 peers 字段."""
        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 200
            data = await resp.json()
            assert "lifecycle" in data, (
                f"/health 响应应含 lifecycle 字段, 实际: {data}"
            )
            assert "peers" in data, (
                f"/health 响应应含 peers 字段, 实际: {data}"
            )

    @pytest.mark.asyncio
    async def test_health_returns_json_with_lifecycle(self, health_monitor_with_lifecycle):
        """/health: lifecycle 字段反映当前状态."""
        _monitor, lifecycle = health_monitor_with_lifecycle
        lifecycle.name = "READY"

        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 200
            data = await resp.json()
            assert data["lifecycle"] == "READY", (
                f"lifecycle 应为 READY, 实际: {data['lifecycle']}"
            )

    @pytest.mark.asyncio
    async def test_unknown_path_returns_404(self, health_monitor: HealthMonitor):
        """未知路径返回 404."""
        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{_TEST_PORT}/health/nonexistent",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 404

    @pytest.mark.asyncio
    async def test_live_and_ready_are_independent(self, health_monitor_with_lifecycle):
        """/health/live 和 /health/ready 分层独立: live 不受 ready 影响."""
        _monitor, lifecycle = health_monitor_with_lifecycle
        lifecycle.name = "STOPPING"

        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"http://127.0.0.1:{_TEST_PORT}/health/live",
                timeout=aiohttp.ClientTimeout(total=2),
            ) as resp_live:
                assert resp_live.status == 200, (
                    "live 应在 STOPPING 时仍返回 200"
                )

            async with session.get(
                f"http://127.0.0.1:{_TEST_PORT}/health/ready",
                timeout=aiohttp.ClientTimeout(total=2),
            ) as resp_ready:
                assert resp_ready.status == 503, (
                    "ready 应在 STOPPING 时返回 503"
                )


class TestHealthMonitorLifecycle:
    """HealthMonitor 启动/停止生命周期."""

    @pytest.mark.asyncio
    async def test_start_stop_idempotent(self):
        """重复 start/stop 不崩溃（二次 stop 是 no-op）."""
        port = _TEST_PORT + 1
        config = HealthMonitorConfig(
            enabled=True,
            self_node_id="test-node",
            health_port=port,
        )
        monitor = HealthMonitor(config=config, peers=[])
        await monitor.start()
        await asyncio.sleep(0.1)
        # 验证服务器可达
        async with aiohttp.ClientSession() as session, session.get(
            f"http://127.0.0.1:{port}/health/live",
            timeout=aiohttp.ClientTimeout(total=2),
        ) as resp:
            assert resp.status == 200
        await monitor.stop()
        # 二次 stop 是 no-op（不崩溃）
        await monitor.stop()

    @pytest.mark.asyncio
    async def test_disabled_monitor_does_not_start(self):
        """enabled=False 时 start() 不启动 HTTP 服务器."""
        port = _TEST_PORT + 2
        config = HealthMonitorConfig(
            enabled=False,
            self_node_id="test-node",
            health_port=port,
        )
        monitor = HealthMonitor(config=config, peers=[])
        await monitor.start()
        await asyncio.sleep(0.05)
        async with aiohttp.ClientSession() as session:
            try:
                await session.get(
                    f"http://127.0.0.1:{port}/health/live",
                    timeout=aiohttp.ClientTimeout(total=0.5),
                )
            except (aiohttp.ClientError, OSError, TimeoutError):
                pass
            else:
                pytest.fail("enabled=False 时不应启动服务器")
        await monitor.stop()


class TestPhiAccrualEdgeCases:
    """Phi Accrual 边界值与暗场景."""

    @staticmethod
    def test_single_heartbeat_zero_phi():
        """仅一次心跳，phi=0（无历史间隔）."""
        import time

        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        phi = monitor.calculate_phi("node1")
        assert phi == pytest.approx(0.0, abs=1e-9), f"仅一次心跳 phi 应为 0, 实际 {phi}"

    @staticmethod
    def test_reset_clears_history():
        """reset() 后 is_dead=False，phi=0."""
        import time

        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now - 200.0)
        monitor.record_heartbeat("node1", now - 195.0)
        assert monitor.is_dead("node1"), "长时间无心跳应为 dead"

        monitor.reset("node1")
        assert not monitor.is_dead("node1"), "reset 后不应为 dead"
        assert monitor.calculate_phi("node1") == pytest.approx(0.0, abs=1e-9), "reset 后 phi 应为 0"

    @staticmethod
    def test_reset_all_clears_all():
        """reset() 无参数清空所有节点."""
        import time

        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now - 200.0)
        monitor.record_heartbeat("node2", now - 200.0)
        monitor.reset()
        assert monitor.calculate_phi("node1") == pytest.approx(0.0, abs=1e-9)
        assert monitor.calculate_phi("node2") == pytest.approx(0.0, abs=1e-9)

    @staticmethod
    def test_very_long_interval_discarded():
        """异常长间隔被丢弃, 不污染历史."""
        import time

        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        monitor = PhiAccrualMonitor(threshold=8.0, history_size=100)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        monitor.record_heartbeat("node1", now + 10000.0)
        stats = monitor.get_stats("node1")
        assert stats["history_size"] == 0, (
            f"异常长间隔应被丢弃, 实际 history_size={stats['history_size']}"
        )

    @staticmethod
    def test_negative_interval_discarded():
        """时钟回退（负间隔）被丢弃，phi 不崩溃."""
        import time

        from corepkg.runtime.health_monitor import PhiAccrualMonitor

        monitor = PhiAccrualMonitor(threshold=8.0)
        now = time.time()
        monitor.record_heartbeat("node1", now)
        monitor.record_heartbeat("node1", now + 5.0)
        monitor.record_heartbeat("node1", now + 3.0)
        phi = monitor.calculate_phi("node1")
        assert phi >= 0.0, f"时钟回退不应导致 phi 异常, 实际 {phi}"


class TestPeerHealthStatusEdge:
    """PeerHealthStatus 边界."""

    @staticmethod
    def test_unknown_node_returns_none():
        """未记录的节点 get_peer_status 返回 None."""
        config = HealthMonitorConfig(
            enabled=True,
            self_node_id="test-node",
            health_port=_TEST_PORT + 3,
        )
        monitor = HealthMonitor(config=config, peers=[])
        assert monitor.get_peer_status("unknown") is None

    @staticmethod
    def test_find_peer_returns_none_for_unknown():
        """未配置的节点 find_peer 返回 None."""
        config = HealthMonitorConfig(
            enabled=True,
            self_node_id="test-node",
            health_port=_TEST_PORT + 3,
        )
        monitor = HealthMonitor(config=config, peers=[])
        assert monitor.find_peer("unknown") is None

    @staticmethod
    def test_find_peer_returns_config():
        """已配置的节点 find_peer 返回其配置."""
        config = HealthMonitorConfig(
            enabled=True,
            self_node_id="test-node",
            health_port=_TEST_PORT + 3,
        )
        peer = PeerHealthConfig(
            name="peer1",
            host="192.168.1.1",
            health_port=8080,
        )
        monitor = HealthMonitor(config=config, peers=[peer])
        found = monitor.find_peer("peer1")
        assert found is not None
        assert found.name == "peer1"
        assert found.host == "192.168.1.1"


__all__ = [
    "TestHealthEndpoints",
    "TestHealthMonitorLifecycle",
    "TestPeerHealthStatusEdge",
    "TestPhiAccrualEdgeCases",
]
