# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App schemas Pydantic 模型单元测试."""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas import (
    AppYamlConfig,
    BotPeerSpec,
    DependencySpec,
    DingtalkSourceSpec,
    ErpClientSourceSpec,
    ErpPeerSpec,
    ErpServerSourceSpec,
    HealthMonitorConfigSpec,
    PeerHealthSpec,
    PillarsConfig,
    RateLimitPillarConfig,
    RootConfig,
    RuleSpec,
    SerializationConfig,
    TickEntrySpec,
    TickSourceSpec,
    TopicRouterPillarConfig,
)
from tests.unit.app.asserts import expect_equal

# RuleSpec 是 discriminated union, 用 TypeAdapter 反序列化 dict 才能走判别路径.
_RULE_SPEC_ADAPTER: TypeAdapter[RuleSpec] = TypeAdapter(RuleSpec)

# ---------------------------------------------------------------------------
# Peer Specs 测试
# ---------------------------------------------------------------------------


class _TestBotPeerSpec:
    @staticmethod
    def test_valid_bot_peer() -> None:
        spec = BotPeerSpec(
            kind="bot",
            name="test_bot",
            app_key="test_key",  # pragma: allowlist secret
            app_secret="test_secret",  # pragma: allowlist secret
            robot_code="test_robot",
        )
        expect_equal(spec.name, "test_bot")
        expect_equal(spec.app_key, "test_key")

    @staticmethod
    def test_bot_peer_with_windows() -> None:
        spec = BotPeerSpec(
            kind="bot",
            name="test_bot",
            app_key="test_key",  # pragma: allowlist secret
            app_secret="test_secret",  # pragma: allowlist secret
            robot_code="test_robot",
            conversation_windows={"window1": "chat_id_1"},
        )
        expect_equal(len(spec.conversation_windows), 1)

    @staticmethod
    def test_bot_peer_extra_fields_forbidden() -> None:
        with pytest.raises(ValidationError):
            BotPeerSpec(
                kind="bot",
                name="test_bot",
                app_key="test_key",  # pragma: allowlist secret
                app_secret="test_secret",  # pragma: allowlist secret
                robot_code="test_robot",
                unknown_field="should_fail",
            )


class _TestErpPeerSpec:
    @staticmethod
    def test_valid_erp_peer() -> None:
        spec = ErpPeerSpec(
            kind="erp",
            name="test_erp",
            ws_url="ws://localhost:8080",
        )
        expect_equal(spec.name, "test_erp")
        expect_equal(spec.default_message_type, "erp.reply")

    @staticmethod
    def test_erp_peer_custom_message_type() -> None:
        spec = ErpPeerSpec(
            kind="erp",
            name="test_erp",
            ws_url="ws://localhost:8080",
            default_message_type="custom.type",
        )
        expect_equal(spec.default_message_type, "custom.type")


# ---------------------------------------------------------------------------
# Source Specs 测试
# ---------------------------------------------------------------------------


class _TestDingtalkSourceSpec:
    @staticmethod
    def test_valid_dingtalk_source() -> None:
        spec = DingtalkSourceSpec(
            kind="dingtalk",
            name="dt_source",
            app_key="app_key",  # pragma: allowlist secret
            app_secret="app_secret",  # pragma: allowlist secret
        )
        expect_equal(spec.name, "dt_source")
        expect_equal(spec.kind, "dingtalk")


class _TestErpServerSourceSpec:
    @staticmethod
    def test_default_values() -> None:
        spec = ErpServerSourceSpec(kind="erp_server")
        expect_equal(spec.bind_host, "127.0.0.1")
        expect_equal(spec.port, 8765)

    @staticmethod
    def test_custom_values() -> None:
        spec = ErpServerSourceSpec(
            kind="erp_server",
            bind_host="0.0.0.0",
            port=9000,
        )
        expect_equal(spec.bind_host, "0.0.0.0")
        expect_equal(spec.port, 9000)


class _TestErpClientSourceSpec:
    @staticmethod
    def test_valid_client_source() -> None:
        spec = ErpClientSourceSpec(
            kind="erp_client",
            name="client1",
            ws_url="ws://server:8080",
        )
        expect_equal(spec.name, "client1")


class _TestTickSourceSpec:
    @staticmethod
    def test_empty_ticks() -> None:
        spec = TickSourceSpec(kind="tick", name="tick1")
        expect_equal(len(spec.ticks), 0)

    @staticmethod
    def test_with_ticks() -> None:
        spec = TickSourceSpec(
            kind="tick",
            name="tick1",
            ticks=[
                TickEntrySpec(id="tick_1", at="09:00", env_type="tick.fire"),
                TickEntrySpec(id="tick_2", at="18:00", env_type="tick.fire"),
            ],
        )
        expect_equal(len(spec.ticks), 2)
        expect_equal(spec.ticks[0].id, "tick_1")
        expect_equal(spec.ticks[0].at, "09:00")


# ---------------------------------------------------------------------------
# Dependency 测试
# ---------------------------------------------------------------------------


class _TestDependencySpec:
    @staticmethod
    def test_with_value() -> None:
        spec = DependencySpec(name="my_dep", value="some_value")
        expect_equal(spec.name, "my_dep")
        expect_equal(spec.value, "some_value")

    @staticmethod
    def test_with_factory() -> None:
        spec = DependencySpec(name="my_dep", factory="app.factories.make_dep")
        expect_equal(spec.factory, "app.factories.make_dep")

    @staticmethod
    def test_both_value_and_factory() -> None:
        spec = DependencySpec(
            name="my_dep",
            value="direct_value",
            factory="app.factories.make_dep",
        )
        expect_equal(spec.value, "direct_value")


# ---------------------------------------------------------------------------
# Pillars 配置测试
# ---------------------------------------------------------------------------


class _TestPillarsConfig:
    @staticmethod
    def test_default_values() -> None:
        config = PillarsConfig()
        expect_equal(config.topic_router.enabled, True)
        expect_equal(config.rate_limit.max_per_minute, 30)
        expect_equal(config.serialization.storage_format, "json")

    @staticmethod
    def test_custom_values() -> None:
        config = PillarsConfig(
            topic_router=TopicRouterPillarConfig(enabled=False),
            rate_limit=RateLimitPillarConfig(max_per_minute=100),
            serialization=SerializationConfig(storage_format="flatbuffers"),
        )
        expect_equal(config.topic_router.enabled, False)
        expect_equal(config.rate_limit.max_per_minute, 100)
        expect_equal(config.serialization.storage_format, "flatbuffers")


class _TestTopicRouterPillarConfig:
    @staticmethod
    def test_default_enabled() -> None:
        config = TopicRouterPillarConfig()
        expect_equal(config.enabled, True)


class _TestRateLimitPillarConfig:
    @staticmethod
    def test_default_max_per_minute() -> None:
        config = RateLimitPillarConfig()
        expect_equal(config.max_per_minute, 30)


class _TestSerializationConfig:
    @staticmethod
    def test_default_format() -> None:
        config = SerializationConfig()
        expect_equal(config.storage_format, "json")

    @staticmethod
    def test_flatbuffers_format() -> None:
        config = SerializationConfig(storage_format="flatbuffers")
        expect_equal(config.storage_format, "flatbuffers")


# ---------------------------------------------------------------------------
# Health Monitor 配置测试
# ---------------------------------------------------------------------------


class _TestHealthMonitorConfigSpec:
    @staticmethod
    def test_default_values() -> None:
        config = HealthMonitorConfigSpec()
        expect_equal(config.enabled, False)
        expect_equal(config.self_node_id, "node")
        expect_equal(config.health_port, 8080)
        expect_equal(config.phi_threshold, 8.0)
        expect_equal(config.check_interval, 5.0)
        expect_equal(len(config.peers), 0)

    @staticmethod
    def test_with_peers() -> None:
        config = HealthMonitorConfigSpec(
            enabled=True,
            self_node_id="main_node",
            peers=[
                PeerHealthSpec(name="peer1", host="{{TEST_PEER_HOST_1}}"),
                PeerHealthSpec(name="peer2", host="{{TEST_PEER_HOST_2}}", health_port=9090),
            ],
        )
        expect_equal(len(config.peers), 2)
        expect_equal(config.peers[0].name, "peer1")
        expect_equal(config.peers[1].health_port, 9090)


class _TestPeerHealthSpec:
    @staticmethod
    def test_default_values() -> None:
        spec = PeerHealthSpec(name="peer1", host="localhost")
        expect_equal(spec.health_port, 8080)
        expect_equal(spec.restart_command, "")


# ---------------------------------------------------------------------------
# RuleSpec 测试
# ---------------------------------------------------------------------------


class _TestRuleSpec:
    @staticmethod
    def test_keyword_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "keyword", "keywords": ["hello", "hi"]},
        )
        expect_equal(spec.kind, "keyword")
        expect_equal(spec.keywords, ["hello", "hi"])

    @staticmethod
    def test_keyword_rule_requires_keywords() -> None:
        with pytest.raises(ValidationError):
            _RULE_SPEC_ADAPTER.validate_python({"kind": "keyword"})

    @staticmethod
    def test_regex_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "regex", "pattern": r"order-\d+"},
        )
        expect_equal(spec.pattern, r"order-\d+")

    @staticmethod
    def test_regex_rule_requires_pattern() -> None:
        with pytest.raises(ValidationError):
            _RULE_SPEC_ADAPTER.validate_python({"kind": "regex"})

    @staticmethod
    def test_msg_kind_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "msg_kind", "kinds": ["text", "image"]},
        )
        expect_equal(spec.kinds, ["text", "image"])

    @staticmethod
    def test_msg_kind_rule_requires_kinds() -> None:
        with pytest.raises(ValidationError):
            _RULE_SPEC_ADAPTER.validate_python({"kind": "msg_kind"})

    @staticmethod
    def test_source_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {
                "kind": "source",
                "source_kind": "dingtalk",
                "source_names": ["bot1", "bot2"],
            },
        )
        expect_equal(spec.source_kind, "dingtalk")
        expect_equal(spec.source_names, ["bot1", "bot2"])

    @staticmethod
    def test_all_rule_requires_rules() -> None:
        with pytest.raises(ValidationError):
            _RULE_SPEC_ADAPTER.validate_python({"kind": "all"})

    @staticmethod
    def test_all_rule_with_sub_rules() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {
                "kind": "all",
                "rules": [
                    {"kind": "keyword", "keywords": ["hello"]},
                    {"kind": "msg_kind", "kinds": ["text"]},
                ],
            },
        )
        expect_equal(len(spec.rules), 2)

    @staticmethod
    def test_any_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {
                "kind": "any",
                "rules": [
                    {"kind": "keyword", "keywords": ["hello"]},
                    {"kind": "keyword", "keywords": ["hi"]},
                ],
            },
        )
        expect_equal(len(spec.rules), 2)

    @staticmethod
    def test_prolog_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "prolog", "file": "business.pl", "query": "matches(X)"},
        )
        expect_equal(spec.file, "business.pl")
        expect_equal(spec.query, "matches(X)")


# ---------------------------------------------------------------------------
# AppConfig 和 RootConfig 测试
# ---------------------------------------------------------------------------


class _TestAppYamlConfig:
    @staticmethod
    def test_default_values() -> None:
        config = AppYamlConfig()
        expect_equal(len(config.peers), 0)
        expect_equal(len(config.sources), 0)
        expect_equal(len(config.handlers), 0)
        expect_equal(len(config.deps), 0)
        expect_equal(config.pillars.topic_router.enabled, True)

    @staticmethod
    def test_full_config() -> None:
        config = AppYamlConfig(
            peers=[
                BotPeerSpec(
                    kind="bot",
                    name="bot1",
                    app_key="key",  # pragma: allowlist secret
                    app_secret="secret",  # pragma: allowlist secret
                    robot_code="robot",
                ),
            ],
            sources=[
                DingtalkSourceSpec(
                    kind="dingtalk",
                    name="dt1",
                    app_key="app_key",  # pragma: allowlist secret
                    app_secret="app_secret",  # pragma: allowlist secret
                ),
            ],
            handlers=["features.handlers.my_handler"],
            deps=[
                DependencySpec(name="db", value="sqlite:///db.sqlite"),
            ],
        )
        expect_equal(len(config.peers), 1)
        expect_equal(len(config.sources), 1)
        expect_equal(len(config.handlers), 1)
        expect_equal(config.deps[0].name, "db")


class _TestRootConfig:
    @staticmethod
    def test_valid_root_config() -> None:
        config = RootConfig(
            app=AppYamlConfig(
                peers=[
                    BotPeerSpec(
                        kind="bot",
                        name="bot1",
                        app_key="key",  # pragma: allowlist secret
                        app_secret="secret",  # pragma: allowlist secret
                        robot_code="robot",
                    ),
                ],
            ),
        )
        expect_equal(config.app.peers[0].name, "bot1")

    @staticmethod
    def test_extra_fields_forbidden() -> None:
        with pytest.raises(ValidationError):
            RootConfig(
                app=AppYamlConfig(),
                unknown_field="should_fail",
            )


# ---------------------------------------------------------------------------
# 边界情况测试
# ---------------------------------------------------------------------------


class _TestEdgeCases:
    @staticmethod
    def test_empty_config() -> None:
        """空配置应该有效."""
        config = RootConfig(app=AppYamlConfig())
        expect_equal(len(config.app.peers), 0)
        expect_equal(len(config.app.sources), 0)

    @staticmethod
    def test_tick_entry_with_content() -> None:
        """Tick 条目可以包含自定义内容."""
        spec = TickEntrySpec(
            id="daily_report",
            at="08:00",
            env_type="tick.fire",
            text="Generate daily report",
            content={"report_type": "sales", "format": "pdf"},
        )
        expect_equal(spec.content["report_type"], "sales")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestBotPeerSpec = _TestBotPeerSpec
TestErpPeerSpec = _TestErpPeerSpec
TestDingtalkSourceSpec = _TestDingtalkSourceSpec
TestErpServerSourceSpec = _TestErpServerSourceSpec
TestErpClientSourceSpec = _TestErpClientSourceSpec
TestTickSourceSpec = _TestTickSourceSpec
TestDependencySpec = _TestDependencySpec
TestPillarsConfig = _TestPillarsConfig
TestTopicRouterPillarConfig = _TestTopicRouterPillarConfig
TestRateLimitPillarConfig = _TestRateLimitPillarConfig
TestSerializationConfig = _TestSerializationConfig
TestHealthMonitorConfigSpec = _TestHealthMonitorConfigSpec
TestPeerHealthSpec = _TestPeerHealthSpec
TestRuleSpec = _TestRuleSpec
TestAppYamlConfig = _TestAppYamlConfig
TestRootConfig = _TestRootConfig
TestEdgeCases = _TestEdgeCases
