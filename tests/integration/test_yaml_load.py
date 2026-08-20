# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""YAML 配置加载集成测试: 环境变量展开、schema 校验、错误路径.

测试场景:
- 正常: 最小配置加载、环境变量展开
- 错误: 缺失字段、未知字段、无效值
- 边界: 空配置、缺少 app 段
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from app.config_loader import load_yaml_text, _expand_env
from app.errors import ConfigLoadError


class TestEnvExpansion:
    """环境变量展开."""

    @staticmethod
    def test_expand_simple_var(monkeypatch: pytest.MonkeyPatch) -> None:
        """${VAR} 展开为环境变量值."""
        monkeypatch.setenv("TEST_VAR", "hello")
        result = _expand_env("${TEST_VAR}")
        assert result == "hello"

    @staticmethod
    def test_expand_missing_var_raises() -> None:
        """缺失的环境变量抛出 ValueError."""
        with pytest.raises(ValueError, match="缺失的环境变量"):
            _expand_env("${NONEXISTENT_VAR_12345}")

    @staticmethod
    def test_expand_in_dict(monkeypatch: pytest.MonkeyPatch) -> None:
        """递归展开字典中的环境变量."""
        monkeypatch.setenv("HOST", "0.0.0.0")
        monkeypatch.setenv("PORT", "8080")
        data = {"host": "${HOST}", "port": "${PORT}"}
        result = _expand_env(data)
        assert result == {"host": "0.0.0.0", "port": "8080"}

    @staticmethod
    def test_expand_in_list(monkeypatch: pytest.MonkeyPatch) -> None:
        """递归展开列表中的环境变量."""
        monkeypatch.setenv("A", "1")
        monkeypatch.setenv("B", "2")
        data = ["${A}", "${B}"]
        result = _expand_env(data)
        assert result == ["1", "2"]

    @staticmethod
    def test_expand_non_string_passthrough() -> None:
        """非字符串值原样返回."""
        assert _expand_env(42) == 42
        assert _expand_env(True) is True
        assert _expand_env(None) is None


class TestYamlLoad:
    """YAML 加载与 Schema 校验."""

    @staticmethod
    def test_load_minimal_yaml(tmp_path: Path) -> None:
        """最小配置: 仅 app 段."""
        yaml_content = """
app:
  peers: []
  sources: []
  handlers: []
"""
        yaml_file = tmp_path / "test.yaml"
        yaml_file.write_text(yaml_content, encoding="utf-8")

        from app.config_loader import load_app_from_yaml
        app = load_app_from_yaml(str(yaml_file))
        assert app is not None
        # 验证 handler 数量为 0
        assert len(app.handlers) == 0

    @staticmethod
    def test_missing_app_section(tmp_path: Path) -> None:
        """缺少 app 段时抛出 ConfigLoadError."""
        yaml_content = "other: {}"
        yaml_file = tmp_path / "test.yaml"
        yaml_file.write_text(yaml_content, encoding="utf-8")

        from app.config_loader import load_app_from_yaml
        with pytest.raises(ConfigLoadError):
            load_app_from_yaml(str(yaml_file))

    @staticmethod
    def test_unknown_field_rejected(tmp_path: Path) -> None:
        """未知字段被 extra='forbid' 拒绝, 错误信息包含字段路径."""
        yaml_content = """
app:
  peers: []
  sources: []
  handlers: []
  unknown_field: true
"""
        yaml_file = tmp_path / "test.yaml"
        yaml_file.write_text(yaml_content, encoding="utf-8")

        from app.config_loader import load_app_from_yaml
        with pytest.raises(ConfigLoadError) as exc_info:
            load_app_from_yaml(str(yaml_file))
        # 结构化断言: 错误消息包含字段路径 unknown_field
        assert "unknown_field" in str(exc_info.value), (
            f"错误消息应包含字段路径 unknown_field, 实际: {exc_info.value}"
        )

    @staticmethod
    def test_unknown_field_rejected_structured(tmp_path: Path) -> None:
        """未知字段被 extra='forbid' 拒绝, 验证结构化错误路径."""
        yaml_content = """
app:
  peers: []
  sources: []
  handlers: []
  unknown_field: true
"""
        yaml_file = tmp_path / "test.yaml"
        yaml_file.write_text(yaml_content, encoding="utf-8")

        from app.config_loader import load_app_from_yaml
        try:
            load_app_from_yaml(str(yaml_file))
            pytest.fail("应抛出 ConfigLoadError")
        except ConfigLoadError as e:
            # ConfigLoadError 包装了 ValidationError
            assert "unknown_field" in str(e), (
                f"错误消息应包含字段路径, 实际: {e}"
            )

    @staticmethod
    def test_file_not_found() -> None:
        """不存在的配置文件抛出 FileNotFoundError."""
        from app.config_loader import load_yaml_text
        with pytest.raises(FileNotFoundError, match="配置文件不存在"):
            load_yaml_text("nonexistent_file_12345.yaml")

    @staticmethod
    def test_root_not_dict(tmp_path: Path) -> None:
        """根节点不是映射时抛出 TypeError (非空列表)."""
        yaml_file = tmp_path / "test.yaml"
        # 注意: 空列表 [] 是 falsy, 会被 `or {}` 回退为 {}
        # 使用非空列表触发 TypeError
        yaml_file.write_text("- item1\n- item2", encoding="utf-8")

        from app.config_loader import load_yaml_text
        with pytest.raises(TypeError, match="根节点必须是映射"):
            load_yaml_text(str(yaml_file))


class TestConfigLoadDarkScenarios:
    """配置加载暗场景."""

    @staticmethod
    def test_empty_yaml_file(tmp_path: Path) -> None:
        """空 YAML 文件返回空 dict."""
        yaml_file = tmp_path / "empty.yaml"
        yaml_file.write_text("", encoding="utf-8")

        from app.config_loader import load_yaml_text
        result = load_yaml_text(str(yaml_file))
        assert isinstance(result, dict)
        assert len(result) == 0

    @staticmethod
    def test_empty_list_yaml_returns_empty_dict(tmp_path: Path) -> None:
        """空列表 YAML 文件被 `or {}` 回退为空 dict (边界行为)."""
        yaml_file = tmp_path / "empty_list.yaml"
        yaml_file.write_text("[]", encoding="utf-8")

        from app.config_loader import load_yaml_text
        result = load_yaml_text(str(yaml_file))
        assert isinstance(result, dict)
        assert len(result) == 0

    @staticmethod
    def test_expand_env_with_field_path(monkeypatch: pytest.MonkeyPatch) -> None:
        """环境变量展开时, 缺失变量报告字段路径."""
        monkeypatch.setenv("KNOWN", "value")
        data = {"nested": {"key": "${MISSING_VAR}"}}
        with pytest.raises(ValueError, match="nested.key"):
            _expand_env(data, field_path="root")

    @staticmethod
    def test_registered_dep_duplicate_raises(tmp_path: Path) -> None:
        """重复注册同名 dep 抛出 ValueError."""
        from app import App
        app = App()
        app.register_dep(my_dep="value1")
        with pytest.raises(ValueError, match="已存在"):
            app.register_dep(my_dep="value2")