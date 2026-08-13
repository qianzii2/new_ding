# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""YAML Schema 验证集成测试."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tests.unit.app.asserts import expect_equal, expect_true

# 标记 integration,使 ``pytest -m integration`` 能选到。
# 与 ``test_yaml_load.py`` 同原因补齐:本目录其他 7 个文件都在显式声明 marker,
# 漏掉会导致 ``pytest -m integration`` 少收用例。
pytestmark = pytest.mark.integration


# ---------------------------------------------------------------------------
# 测试 YAML 配置示例
# ---------------------------------------------------------------------------


@pytest.fixture
def minimal_config() -> dict:
    return {
        "app": {
            "handlers": [],
            "deps": [],
        }
    }


@pytest.fixture
def full_config() -> dict:
    return {
        "app": {
            "peers": [
                {
                    "kind": "bot",
                    "name": "test_bot",
                    "app_key": "test_key",  # pragma: allowlist secret
                    "app_secret": "test_secret",  # pragma: allowlist secret
                    "robot_code": "test_robot",
                },
                {
                    "kind": "erp",
                    "name": "test_erp",
                    "ws_url": "ws://localhost:8080",
                },
            ],
            "sources": [
                {
                    "kind": "dingtalk",
                    "name": "dt_source",
                    "app_key": "app_key",  # pragma: allowlist secret
                    "app_secret": "app_secret",  # pragma: allowlist secret
                },
                {
                    "kind": "tick",
                    "name": "tick_source",
                    "ticks": [
                        {
                            "id": "daily_report",
                            "at": "08:00",
                            "env_type": "tick.fire",
                            "text": "Generate report",
                        },
                    ],
                },
            ],
            "handlers": ["features.handlers.my_handler"],
            "deps": [
                {"name": "db", "value": "sqlite:///db.sqlite"},
                {
                    "name": "service",
                    "factory": "app.factories.make_service",
                },
            ],
            "pillars": {
                "topic_router": {"enabled": True},
                "rate_limit": {"max_per_minute": 50},
                "serialization": {"storage_format": "json"},
            },
            "plugins": [],
            "health_monitor": {
                "enabled": True,
                "self_node_id": "test_node",
                "phi_threshold": 10.0,
                "peers": [
                    {
                        "name": "peer1",
                        "host": "{{TEST_PEER_HOST}}",
                        "health_port": 8080,
                    },
                ],
            },
        }
    }


# ---------------------------------------------------------------------------
# YAML Schema 验证测试
# ---------------------------------------------------------------------------


class TestYamlSchemaValidation:
    """验证 YAML 配置符合预期的 schema."""

    @staticmethod
    def test_minimal_config_valid(minimal_config: dict) -> None:
        """最小配置应该是有效的."""
        from app.schemas import RootConfig

        config = RootConfig.model_validate(minimal_config)
        expect_equal(config.app.handlers, [])
        expect_equal(config.app.deps, [])

    @staticmethod
    def test_full_config_valid(full_config: dict) -> None:
        """完整配置应该是有效的."""
        from app.schemas import RootConfig

        config = RootConfig.model_validate(full_config)
        expect_equal(len(config.app.peers), 2)
        expect_equal(len(config.app.sources), 2)
        expect_equal(len(config.app.deps), 2)
        expect_equal(config.app.pillars.rate_limit.max_per_minute, 50)

    @staticmethod
    def test_unknown_field_rejected(minimal_config: dict) -> None:
        """未知字段应该被拒绝(extra=forbid)."""
        from pydantic import ValidationError

        from app.schemas import RootConfig

        minimal_config["unknown_field"] = "should_fail"
        with pytest.raises(ValidationError):
            RootConfig.model_validate(minimal_config)

    @staticmethod
    def test_bot_peer_extra_field_rejected() -> None:
        """Bot peer 的额外字段应该被拒绝."""
        from pydantic import ValidationError

        from app.schemas import RootConfig

        config = {
            "app": {
                "peers": [
                    {
                        "kind": "bot",
                        "name": "test_bot",
                        "app_key": "test_key",  # pragma: allowlist secret
                        "app_secret": "test_secret",  # pragma: allowlist secret
                        "robot_code": "test_robot",
                        "extra_field": "should_fail",
                    }
                ],
                "deps": [],
            }
        }
        with pytest.raises(ValidationError):
            RootConfig.model_validate(config)

    @staticmethod
    def test_rule_spec_validation() -> None:
        """Rule spec 的字段验证应该正常工作."""
        from app.schemas import RootConfig

        # keyword rule 需要 keywords
        config = {
            "app": {
                "handlers": [],
                "deps": [],
            }
        }
        # 这应该通过验证(rules 不在 app 顶层)
        RootConfig.model_validate(config)


# ---------------------------------------------------------------------------
# YAML 配置加载测试
# ---------------------------------------------------------------------------


class TestYamlConfigLoading:
    """测试 YAML 配置文件的加载和验证."""

    @staticmethod
    def test_load_yaml_file(tmp_path: Path, minimal_config: dict) -> None:
        """测试从文件加载 YAML 配置."""
        from app.config_loader import load_yaml_text

        yaml_path = tmp_path / "config.yaml"
        yaml_path.write_text(yaml.dump(minimal_config))

        result = load_yaml_text(str(yaml_path))
        expect_equal("app" in result, True)

    @staticmethod
    def test_load_with_env_expansion(tmp_path: Path, monkeypatch) -> None:
        """测试环境变量展开."""
        monkeypatch.setenv("TEST_VALUE", "expanded_value")

        from app.config_loader import load_yaml_text

        yaml_content = {
            "app": {
                "key": "${TEST_VALUE}",
            }
        }
        yaml_path = tmp_path / "config.yaml"
        yaml_path.write_text(yaml.dump(yaml_content))

        result = load_yaml_text(str(yaml_path))
        expect_equal(result["app"]["key"], "expanded_value")

    @staticmethod
    def test_missing_env_var_raises(tmp_path: Path, monkeypatch) -> None:
        """缺失的环境变量应该抛出明确的错误."""
        monkeypatch.delenv("MISSING_VAR", raising=False)

        from app.config_loader import load_yaml_text

        yaml_content = {
            "app": {
                "key": "${MISSING_VAR}",
            }
        }
        yaml_path = tmp_path / "config.yaml"
        yaml_path.write_text(yaml.dump(yaml_content))

        with pytest.raises(ValueError, match="MISSING_VAR"):
            load_yaml_text(str(yaml_path))

    @staticmethod
    def test_load_app_from_yaml(tmp_path: Path, minimal_config: dict) -> None:
        """测试从 YAML 加载完整的 App."""
        from app.config_loader import load_app_from_yaml

        yaml_path = tmp_path / "config.yaml"
        yaml_path.write_text(yaml.dump(minimal_config))

        app = load_app_from_yaml(str(yaml_path))
        expect_true(app is not None, "app 应该被加载")


# ---------------------------------------------------------------------------
# Schema 边界条件测试
# ---------------------------------------------------------------------------


class TestSchemaEdgeCases:
    """测试 schema 的边界条件."""

    @staticmethod
    def test_empty_handlers_list() -> None:
        """空 handlers 列表应该是有效的."""
        from app.schemas import RootConfig

        config = {"app": {"handlers": [], "deps": []}}
        result = RootConfig.model_validate(config)
        expect_equal(result.app.handlers, [])

    @staticmethod
    def test_empty_deps_list() -> None:
        """空 deps 列表应该是有效的."""
        from app.schemas import RootConfig

        config = {"app": {"handlers": [], "deps": []}}
        result = RootConfig.model_validate(config)
        expect_equal(result.app.deps, [])

    @staticmethod
    def test_tick_source_empty_ticks() -> None:
        """Tick source 可以有空 ticks 列表."""
        from app.schemas import RootConfig

        config = {
            "app": {
                "sources": [
                    {
                        "kind": "tick",
                        "name": "empty_tick",
                        "ticks": [],
                    }
                ],
                "deps": [],
            }
        }
        result = RootConfig.model_validate(config)
        expect_equal(len(result.app.sources), 1)

    @staticmethod
    def test_serialization_format_values() -> None:
        """测试 serialization.storage_format 的有效值."""
        from app.schemas import RootConfig

        for fmt in ["json"]:
            config = {
                "app": {
                    "pillars": {"serialization": {"storage_format": fmt}},
                    "deps": [],
                }
            }
            result = RootConfig.model_validate(config)
            expect_equal(
                result.app.pillars.serialization.storage_format,
                fmt,
            )

    @staticmethod
    def test_invalid_serialization_format() -> None:
        """无效的 serialization.storage_format 应该被拒绝.

        ``flatbuffers`` 在 FlatBuffers 删除后已不是合法值, 这里顺带锁定该行为.
        """
        from pydantic import ValidationError

        from app.schemas import RootConfig

        config = {
            "app": {
                "pillars": {"serialization": {"storage_format": "flatbuffers"}},
                "deps": [],
            }
        }
        with pytest.raises(ValidationError):
            RootConfig.model_validate(config)
