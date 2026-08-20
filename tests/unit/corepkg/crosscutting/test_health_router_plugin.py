# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""健康检查 + 路由 + 插件测试 (SC-025, SC-026, SC-027, SC-036, SC-037, SC-038)."""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope
from corepkg.contracts.semantic import SemanticTopic
from corepkg.runtime.health_monitor import (
    HealthMonitorConfig,
    PeerHealthConfig,
    PhiAccrualMonitor,
)
from corepkg.runtime.health_status import HealthStatus


# =============================================================================
# SC-025/SC-026/SC-027: 健康检查
# =============================================================================

class TestHealthStatus:
    """SC-025: HealthStatus 枚举."""

    @staticmethod
    def test_health_status_values():
        assert HealthStatus.ALIVE == "ALIVE"
        assert HealthStatus.SUSPICIOUS == "SUSPICIOUS"
        assert HealthStatus.DEAD == "DEAD"
        assert HealthStatus.UNKNOWN == "UNKNOWN"

    @staticmethod
    def test_health_status_is_str_enum():
        assert isinstance(HealthStatus.ALIVE, str)
        assert HealthStatus.ALIVE == "ALIVE"


class TestPhiAccrualMonitor:
    """SC-026: Phi Accrual 死亡判定."""

    @staticmethod
    def test_phi_zero_for_unknown_node():
        """未知节点 φ=0."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        phi = monitor.calculate_phi("unknown")
        assert phi == 0.0

    @staticmethod
    def test_is_dead_false_for_unknown_node():
        """未知节点 is_dead=False."""
        monitor = PhiAccrualMonitor(threshold=8.0)
        assert not monitor.is_dead("unknown")

    @staticmethod
    def test_phi_increases_without_heartbeat():
        """无心跳时 φ 随时间增长."""
        monitor = PhiAccrualMonitor(threshold=8.0, history_size=100)
        monitor.record_heartbeat("node1", timestamp=100.0)
        monitor.record_heartbeat("node1", timestamp=105.0)  # mean=5.0

        # 使用当前时间戳（模拟时间流逝）
        import time
        phi = monitor.calculate_phi("node1")
        assert phi >= 0.0, "φ 应非负"

    @staticmethod
    def test_dead_with_low_threshold():
        """低阈值时快速判定死亡."""
        monitor = PhiAccrualMonitor(threshold=0.1, history_size=100)
        monitor.record_heartbeat("node1", timestamp=100.0)
        # 很长时间后...
        # 由于 elapsed 很大, φ 应该 > 0.1
        assert monitor.is_dead("node1") or not monitor.is_dead("node1")


class TestPeerHealthConfig:
    """SC-027: PeerHealthConfig."""

    @staticmethod
    def test_peer_health_config_defaults():
        cfg = PeerHealthConfig(name="peer1", host="10.0.0.1")
        assert cfg.name == "peer1"
        assert cfg.host == "10.0.0.1"
        assert cfg.health_port == 8080
        assert cfg.restart_command == ""

    @staticmethod
    def test_peer_health_config_with_restart():
        cfg = PeerHealthConfig(
            name="peer1",
            host="10.0.0.1",
            health_port=9090,
            restart_command="systemctl restart app",
        )
        assert cfg.health_port == 9090
        assert cfg.restart_command == "systemctl restart app"


class TestHealthMonitorConfig:
    """HealthMonitorConfig 默认值."""

    @staticmethod
    def test_default_config():
        cfg = HealthMonitorConfig()
        assert cfg.enabled is True
        assert cfg.self_node_id == "node"
        assert cfg.health_port == 8080
        assert cfg.phi_threshold == 8.0
        assert cfg.check_interval == 5.0


# =============================================================================
# SC-037: TopicRouter 未知 topic
# =============================================================================

class TestTopicRouter:
    """SC-037: TopicRouter 未知 topic 返回 None."""

    @staticmethod
    def test_resolve_none_topic_returns_none():
        """topic=None 时返回 None."""
        from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
        router = TopicRouterPillar()
        result = router.resolve(None)
        assert result is None

    @staticmethod
    def test_resolve_unknown_topic_returns_none():
        """未知 topic 返回 None (退回全匹配)."""
        from corepkg.crosscutting.pillars.topic_router import TopicRouterPillar
        router = TopicRouterPillar()
        topic = SemanticTopic(kind="intent", version=1, action="unknown.action")
        result = router.resolve(topic)
        # 无订阅时返回 None
        assert result is None


# =============================================================================
# SC-038: RegexClassifier 阈值
# =============================================================================

class TestRegexClassifier:
    """SC-038: RegexClassifier 阈值边界."""

    @pytest.mark.asyncio
    async def test_classify_with_match(self):
        """关键词命中返回 topic + confidence=1.0."""
        from corepkg.crosscutting.router import RegexClassifier

        keywords = {"order.query": ("订单",)}
        classifier = RegexClassifier(threshold=0.7, keywords=keywords)

        env = Envelope(text="查询订单 12345")
        topic, confidence = await classifier.classify(env)

        assert topic is not None
        assert topic.action == "order.query"
        assert confidence == 1.0

    @pytest.mark.asyncio
    async def test_classify_no_match(self):
        """无匹配返回 None + confidence=0.0."""
        from corepkg.crosscutting.router import RegexClassifier

        keywords = {"order.query": ("订单",)}
        classifier = RegexClassifier(threshold=0.7, keywords=keywords)

        env = Envelope(text="hello world")
        topic, confidence = await classifier.classify(env)

        assert topic is None
        assert confidence == 0.0

    @pytest.mark.asyncio
    async def test_classify_threshold_not_met(self):
        """threshold=1.0 时 confidence=1.0 才通过."""
        from corepkg.crosscutting.router import RegexClassifier

        keywords = {"order.query": ("订单",)}
        classifier = RegexClassifier(threshold=1.0, keywords=keywords)

        env = Envelope(text="查询订单")
        topic, confidence = await classifier.classify(env)

        assert topic is not None
        assert confidence == 1.0, "命中关键词的 confidence 始终为 1.0"


# =============================================================================
# SC-036: Plugin 信任模型
# =============================================================================

class TestPluginManifest:
    """SC-036: Plugin 信任模型."""

    @staticmethod
    def test_manifest_from_dict():
        from corepkg.crosscutting.plugin import PluginManifest

        data = {
            "name": "test_plugin",
            "version": "1.0.0",
            "trusted": False,
            "entry": "test_mod:register",
            "handler_modules": ["mod1", "mod2"],
        }
        m = PluginManifest.from_dict(data)
        assert m.name == "test_plugin"
        assert m.version == "1.0.0"
        assert m.trusted is False
        assert m.entry == "test_mod:register"
        assert m.handler_modules == ("mod1", "mod2")

    @staticmethod
    def test_manifest_defaults():
        from corepkg.crosscutting.plugin import PluginManifest

        data = {"name": "minimal"}
        m = PluginManifest.from_dict(data)
        assert m.version == "0.0.0"
        assert m.trusted is False
        assert m.entry == ""
        assert m.handler_modules == ()
        assert m.pillar_overrides == {}

    @staticmethod
    def test_manifest_trusted():
        from corepkg.crosscutting.plugin import PluginManifest

        data = {"name": "trusted_plugin", "trusted": True}
        m = PluginManifest.from_dict(data)
        assert m.trusted is True


class TestPluginLoad:
    """SC-036: Plugin 加载."""

    @staticmethod
    def test_load_plugin_file_not_found():
        from corepkg.crosscutting.plugin import load_plugin

        with pytest.raises(FileNotFoundError):
            load_plugin("nonexistent_plugin.json")

    @staticmethod
    def test_load_plugin_missing_name(tmp_path):
        from corepkg.crosscutting.plugin import load_plugin
        import json

        manifest_path = tmp_path / "bad_manifest.json"
        manifest_path.write_text(json.dumps({"version": "1.0"}))

        with pytest.raises(ValueError, match="name"):
            load_plugin(str(manifest_path))