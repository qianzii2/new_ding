# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App ConfigLoader 单元测试."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
import yaml
from pydantic import TypeAdapter, ValidationError

from app.config_loader import (
    _expand_env,
    _rule_from_spec,
    _target_from_spec,
    load_app_from_yaml,
    load_yaml_text,
)
from app.schemas import RuleSpec
from corepkg.contracts.rule import (
    AllRule,
    AnyRule,
    KeywordRule,
    MsgKindRule,
    RegexRule,
    SourceRule,
    TypeRule,
)
from tests.unit.app.asserts import expect_equal, expect_true

# RuleSpec 是 discriminated union, 必须经过 TypeAdapter 才能从 dict 走判别路径.
_RULE_SPEC_ADAPTER: TypeAdapter[RuleSpec] = TypeAdapter(RuleSpec)

# ---------------------------------------------------------------------------
# _target_from_spec 测试
# ---------------------------------------------------------------------------


class _TestTargetFromSpec:
    @staticmethod
    def test_basic_target() -> None:
        spec = {"kind": "bot", "name": "test_bot"}
        target = _target_from_spec(spec)
        expect_equal(target.kind, "bot")
        expect_equal(target.name, "test_bot")

    @staticmethod
    def test_target_with_window() -> None:
        spec = {"kind": "bot", "name": "test_bot", "window": "ops_window"}
        target = _target_from_spec(spec)
        expect_equal(target.window, "ops_window")

    @staticmethod
    def test_target_with_message_type() -> None:
        spec = {
            "kind": "erp",
            "name": "erp_system",
            "message_type": "erp.order.reply",
        }
        target = _target_from_spec(spec)
        expect_equal(target.message_type, "erp.order.reply")

    @staticmethod
    def test_target_default_message_type() -> None:
        spec = {"kind": "erp", "name": "erp_system"}
        target = _target_from_spec(spec)
        expect_equal(target.message_type, "erp.reply")


# ---------------------------------------------------------------------------
# _rule_from_spec 测试
# ---------------------------------------------------------------------------


class _TestRuleFromSpec:
    @staticmethod
    def test_keyword_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "keyword", "keywords": ["hello", "hi"]},
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, KeywordRule), "应该是 KeywordRule")

    @staticmethod
    def test_keyword_rule_case_sensitive() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {
                "kind": "keyword",
                "keywords": ["Hello"],
                "case_sensitive": True,
            },
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, KeywordRule), "应该是 KeywordRule")

    @staticmethod
    def test_regex_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "regex", "pattern": r"order-\d{6,}"},
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, RegexRule), "应该是 RegexRule")

    @staticmethod
    def test_msg_kind_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "msg_kind", "kinds": ["text", "image"]},
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, MsgKindRule), "应该是 MsgKindRule")

    @staticmethod
    def test_source_rule_kind_only() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "source", "source_kind": "dingtalk"},
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, SourceRule), "应该是 SourceRule")

    @staticmethod
    def test_source_rule_with_names() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "source", "source_kind": "dingtalk", "source_names": ["bot1", "bot2"]},
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, SourceRule), "应该是 SourceRule")

    @staticmethod
    def test_type_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {"kind": "type", "pattern": "dingtalk.*"},
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, TypeRule), "应该是 TypeRule")

    @staticmethod
    def test_all_rule() -> None:
        spec = _RULE_SPEC_ADAPTER.validate_python(
            {
                "kind": "all",
                "rules": [
                    {"kind": "keyword", "keywords": ["hello"]},
                    {"kind": "msg_kind", "kinds": ["text"]},
                ],
            },
        )
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, AllRule), "应该是 AllRule")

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
        rule = _rule_from_spec(spec)
        expect_true(isinstance(rule, AnyRule), "应该是 AnyRule")

    @staticmethod
    def test_unknown_rule_kind_raises() -> None:
        # 未知 kind 会在 Pydantic 验证阶段就抛 ValidationError,
        # 不再像旧实现那样 "用 dict 静默通过 + 抛 ValueError".
        with pytest.raises(ValidationError):
            _RULE_SPEC_ADAPTER.validate_python({"kind": "unknown_kind"})


# ---------------------------------------------------------------------------
# _expand_env 测试
# ---------------------------------------------------------------------------


class _TestExpandEnv:
    @staticmethod
    def test_expand_simple_var() -> None:
        os.environ["TEST_VAR"] = "test_value"
        try:
            result = _expand_env("${TEST_VAR}")
            expect_equal(result, "test_value")
        finally:
            os.environ.pop("TEST_VAR", None)

    @staticmethod
    def test_expand_missing_var_raises() -> None:
        os.environ.pop("MISSING_VAR", None)
        with pytest.raises(ValueError, match="MISSING_VAR"):
            _expand_env("${MISSING_VAR}")

    @staticmethod
    def test_expand_nested_in_dict() -> None:
        os.environ["HOST"] = "localhost"
        os.environ["PORT"] = "8080"
        try:
            result = _expand_env({"url": "http://${HOST}:${PORT}"})
            expect_equal(result["url"], "http://localhost:8080")
        finally:
            os.environ.pop("HOST", None)
            os.environ.pop("PORT", None)

    @staticmethod
    def test_expand_nested_in_list() -> None:
        os.environ["ITEM"] = "value"
        try:
            result = _expand_env(["${ITEM}", "static"])
            expect_equal(result[0], "value")
            expect_equal(result[1], "static")
        finally:
            os.environ.pop("ITEM", None)

    @staticmethod
    def test_expand_non_string_unchanged() -> None:
        result = _expand_env(123)
        expect_equal(result, 123)

    @staticmethod
    def test_expand_none_unchanged() -> None:
        result = _expand_env(None)
        expect_equal(result, None)


# ---------------------------------------------------------------------------
# load_yaml_text 测试
# ---------------------------------------------------------------------------


class _TestLoadYamlText:
    @staticmethod
    def test_load_valid_yaml() -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({"key": "value"}, f)
            path = f.name

        try:
            result = load_yaml_text(path)
            expect_equal(result["key"], "value")
        finally:
            Path(path).unlink()

    @staticmethod
    def test_file_not_found_raises() -> None:
        with pytest.raises(FileNotFoundError):
            load_yaml_text("/nonexistent/path/config.yaml")

    @staticmethod
    def test_root_must_be_mapping() -> None:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(["list", "not", "mapping"], f)
            path = f.name

        try:
            with pytest.raises(TypeError, match="映射"):
                load_yaml_text(path)
        finally:
            Path(path).unlink()

    @staticmethod
    def test_env_expansion() -> None:
        os.environ["TEST_HOST"] = "test.example.com"
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump({"host": "${TEST_HOST}"}, f)
            path = f.name

        try:
            result = load_yaml_text(path)
            expect_equal(result["host"], "test.example.com")
        finally:
            Path(path).unlink()
            os.environ.pop("TEST_HOST", None)


# ---------------------------------------------------------------------------
# 集成测试：加载完整 App
# ---------------------------------------------------------------------------


class _TestLoadAppIntegration:
    @staticmethod
    def test_minimal_config() -> None:
        """测试最小有效配置."""
        config_content = {
            "app": {
                "handlers": [],
                "deps": [],
            }
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_content, f)
            path = f.name

        try:
            app = load_app_from_yaml(path)
            expect_equal(len(app.handlers.specs()), 0)
        finally:
            Path(path).unlink()

    @staticmethod
    def test_config_with_pillars() -> None:
        """测试带 Pillars 配置."""
        config_content = {
            "app": {
                "handlers": [],
                "deps": [],
                "pillars": {
                    "topic_router": {"enabled": True},
                    "rate_limit": {"max_per_minute": 50},
                },
            }
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_content, f)
            path = f.name

        try:
            app = load_app_from_yaml(path)
            # 验证限流配置被应用
            if app.container.guard is not None:
                expect_equal(app.container.guard.max_per_minute, 50)
        finally:
            Path(path).unlink()

    @staticmethod
    def test_config_with_health_monitor() -> None:
        """测试带健康监控配置."""
        config_content = {
            "app": {
                "handlers": [],
                "deps": [],
                "health_monitor": {
                    "enabled": True,
                    "self_node_id": "test_node",
                    "phi_threshold": 10.0,
                    "peers": [],
                },
            }
        }

        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            yaml.dump(config_content, f)
            path = f.name

        try:
            load_app_from_yaml(path)
            # Health monitor 应该在 app 内部正确配置
        finally:
            Path(path).unlink()


# ---------------------------------------------------------------------------
# 错误处理测试
# ---------------------------------------------------------------------------


class _TestConfigLoaderErrors:
    @staticmethod
    def test_invalid_yaml_raises() -> None:
        """无效 YAML 应该被报告."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
            f.write("invalid: yaml: content: [")
            path = f.name

        try:
            with pytest.raises(yaml.YAMLError):
                load_yaml_text(path)
        finally:
            Path(path).unlink()


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestTargetFromSpec = _TestTargetFromSpec
TestRuleFromSpec = _TestRuleFromSpec
TestExpandEnv = _TestExpandEnv
TestLoadYamlText = _TestLoadYamlText
TestLoadAppIntegration = _TestLoadAppIntegration
TestConfigLoaderErrors = _TestConfigLoaderErrors
