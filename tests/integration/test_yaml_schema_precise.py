# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""YAML Schema 精确断言测试 (SC-007, SC-008, SC-039).

测试场景:
- SC-007: extra="forbid" 拒绝额外字段, 字段路径精确断言
- SC-008: 环境变量缺失报错含字段路径
- SC-039: 配置文件不存在
"""

from __future__ import annotations

import os

import pytest
import yaml
from pydantic import ValidationError

from app.config_loader import _expand_env, load_app_from_yaml, load_yaml_text
from app.schemas import RootConfig


class TestExtraForbid:
    """SC-007: extra="forbid" 拒绝额外字段."""

    @staticmethod
    def test_extra_field_in_peer_rejected():
        """Bot Peer 含额外字段应被拒绝, loc 指向额外字段路径."""
        raw = {
            "app": {
                "peers": [
                    {
                        "kind": "bot",
                        "name": "test_bot",
                        "app_key": "key",
                        "app_secret": "secret",
                        "robot_code": "code",
                        "unknown_field": "should_be_rejected",
                    }
                ]
            }
        }
        with pytest.raises(ValidationError) as exc_info:
            RootConfig.model_validate(raw)

        errors = exc_info.value.errors(include_url=False)
        assert len(errors) >= 1
        # 验证错误类型为 extra_forbidden
        extra_errors = [e for e in errors if e["type"] == "extra_forbidden"]
        assert len(extra_errors) >= 1, f"应有 extra_forbidden 错误, 实际: {errors}"
        # 验证 loc 指向额外字段路径
        assert extra_errors[0]["loc"] == ("app", "peers", 0, "bot", "unknown_field")

    @staticmethod
    def test_extra_field_in_source_rejected():
        """Source 含额外字段应被拒绝."""
        raw = {
            "app": {
                "sources": [
                    {
                        "kind": "dingtalk",
                        "name": "test",
                        "app_key": "key",
                        "app_secret": "secret",
                        "extra_thing": 42,
                    }
                ]
            }
        }
        with pytest.raises(ValidationError) as exc_info:
            RootConfig.model_validate(raw)

        errors = exc_info.value.errors(include_url=False)
        extra_errors = [e for e in errors if e["type"] == "extra_forbidden"]
        assert len(extra_errors) >= 1

    @staticmethod
    def test_extra_field_at_root_rejected():
        """YAML 根节点含额外字段应被拒绝."""
        raw = {
            "app": {
                "peers": [],
                "unknown_root_field": "nope",
            }
        }
        with pytest.raises(ValidationError) as exc_info:
            RootConfig.model_validate(raw)

        errors = exc_info.value.errors(include_url=False)
        extra_errors = [e for e in errors if e["type"] == "extra_forbidden"]
        assert len(extra_errors) >= 1

    @staticmethod
    def test_valid_config_passes():
        """合法配置应正常通过."""
        raw = {
            "app": {
                "peers": [
                    {
                        "kind": "bot",
                        "name": "test",
                        "app_key": "key",
                        "app_secret": "secret",
                        "robot_code": "code",
                    }
                ]
            }
        }
        cfg = RootConfig.model_validate(raw)
        assert cfg.app.peers[0].name == "test"


class TestEnvExpansion:
    """SC-008: 环境变量展开错误."""

    @staticmethod
    def test_missing_env_var_reports_field_path():
        """缺失环境变量时, 错误消息含字段路径."""
        value = {"key": "${MISSING_ENV_XYZ_12345}"}
        with pytest.raises(ValueError, match="MISSING_ENV_XYZ_12345"):
            _expand_env(value, field_path="test.field")

    @staticmethod
    def test_missing_env_var_in_nested_path():
        """嵌套字段中缺失环境变量, 路径完整."""
        value = {"outer": {"inner": "${MISSING_NESTED_VAR}"}}
        with pytest.raises(ValueError, match="MISSING_NESTED_VAR"):
            _expand_env(value, field_path="peers.0.app_key")

    @staticmethod
    def test_env_var_expansion_success():
        """环境变量存在时正常展开."""
        os.environ["TEST_EXPAND_VAR"] = "expanded_value"
        try:
            value = {"key": "${TEST_EXPAND_VAR}"}
            result = _expand_env(value)
            assert result["key"] == "expanded_value"
        finally:
            del os.environ["TEST_EXPAND_VAR"]

    @staticmethod
    def test_no_env_var_in_string():
        """不含环境变量的字符串原样返回."""
        result = _expand_env("plain_string")
        assert result == "plain_string"


class TestConfigFileNotFound:
    """SC-039: 配置文件不存在."""

    @staticmethod
    def test_load_yaml_text_file_not_found():
        """不存在的配置文件抛出 FileNotFoundError."""
        with pytest.raises(FileNotFoundError, match="nonexistent_config"):
            load_yaml_text("nonexistent_config.yaml")

    @staticmethod
    def test_load_yaml_text_example_hint():
        """当 .example 文件存在时, 错误信息提示参考."""
        # 使用 configs/app.yaml 路径, 但 .gitignore 会忽略它
        path = "configs/app.yaml"
        if not os.path.exists(path):
            with pytest.raises(FileNotFoundError, match="app.yaml.example"):
                load_yaml_text(path)


class TestMissingField:
    """Schema 必填字段缺失."""

    @staticmethod
    def test_missing_required_field_reports_loc():
        """必填字段缺失时, loc 精确指向字段路径."""
        raw = {
            "app": {
                "peers": [
                    {
                        "kind": "bot",
                        # name 缺失
                        "app_key": "k",
                        "app_secret": "s",
                        "robot_code": "c",
                    }
                ]
            }
        }
        with pytest.raises(ValidationError) as exc_info:
            RootConfig.model_validate(raw)

        errors = exc_info.value.errors(include_url=False)
        missing = [e for e in errors if e["type"] == "missing"]
        assert len(missing) >= 1
        assert missing[0]["loc"] == ("app", "peers", 0, "bot", "name")

    @staticmethod
    def test_wrong_type_reports_loc():
        """类型错误时, loc 精确指向字段路径."""
        raw = {
            "app": {
                "peers": [
                    {
                        "kind": "bot",
                        "name": "test",
                        "app_key": 123,  # 应为 str
                        "app_secret": "s",
                        "robot_code": "c",
                    }
                ]
            }
        }
        with pytest.raises(ValidationError) as exc_info:
            RootConfig.model_validate(raw)

        errors = exc_info.value.errors(include_url=False)
        assert len(errors) >= 1
        assert errors[0]["loc"] == ("app", "peers", 0, "bot", "app_key")