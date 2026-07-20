# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""YAML pydantic schema 验证测试。."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml

from tests.integration.asserts import expect_equal, expect_in, expect_is_none

if TYPE_CHECKING:
    from pathlib import Path

# YAML 装载时构造 BotInstance;未装钉钉 SDK 时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _write_yaml(tmp_path: Path, body: dict) -> Path:
    p = tmp_path / "app.yaml"
    p.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
    return p


def _minimal_app_yaml() -> dict:
    return {
        "app": {
            "peers": [
                {
                    "kind": "bot",
                    "name": "default",
                    "app_key": "k",
                    "app_secret": "s",
                    "robot_code": "r",
                    "conversation_windows": {"default": "oc"},
                    "webhooks": {"default": "https://example.com/hook"},
                }
            ],
            "sources": [
                {
                    "kind": "tick",
                    "name": "tick",
                    "ticks": [{"id": "t1", "at": "00:00"}],
                }
            ],
            "handler_modules": [],
            "deps": [],
        },
    }


# ---------------------------------------------------------------------------
# Schema 校验失败含字段路径
# ---------------------------------------------------------------------------


class TestValidationErrors:
    """验证错误测试。."""

    @staticmethod
    def test_missing_app_key_reports_field_path(tmp_path: Path) -> None:
        """验证缺少 app_key 时报错包含字段路径。."""
        from app import App, ConfigLoadError  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        del body["app"]["peers"][0]["app_key"]
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        # pydantic discriminated union 把子类型 tag 加进 loc
        expect_in("app_key", str(exc_info.value), '"app_key" in str(exc_info.value)')
        expect_in("peers.0", str(exc_info.value), '"peers.0" in str(exc_info.value)')
        expect_in("Field required", str(exc_info.value), '"Field required" in str(exc_info.value)')

    @staticmethod
    def test_missing_source_ws_url_reports_field_path(tmp_path: Path) -> None:
        """验证缺少 ws_url 时报错包含字段路径。."""
        from app import App, ConfigLoadError  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        body["app"]["sources"] = [{"kind": "erp_client", "name": "erp"}]
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        expect_in("ws_url", str(exc_info.value), '"ws_url" in str(exc_info.value)')
        expect_in("sources.0", str(exc_info.value), '"sources.0" in str(exc_info.value)')

    @staticmethod
    def test_wrong_kind_rejected(tmp_path: Path) -> None:
        """验证错误的 kind 被拒绝。."""
        from app import App, ConfigLoadError  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        body["app"]["peers"][0]["kind"] = "wechat"
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        expect_in("peers.0", str(exc_info.value), '"peers.0" in str(exc_info.value)')
        expect_in("wechat", str(exc_info.value), '"wechat" in str(exc_info.value)')

    @staticmethod
    def test_extra_field_rejected(tmp_path: Path) -> None:
        """验证额外字段被拒绝。."""
        from app import App, ConfigLoadError  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        body["app"]["peers"][0]["unknown_field"] = "x"
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        expect_in("unknown_field", str(exc_info.value), '"unknown_field" in str(exc_info.value)')

    @staticmethod
    def test_int_port_string_rejected(tmp_path: Path) -> None:
        """验证端口类型错误被拒绝。."""
        from app import App, ConfigLoadError  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        body["app"]["sources"] = [
            {
                "kind": "erp_server",
                "bind_host": "0.0.0.0",  # ruff:ignore[hardcoded-bind-all-interfaces] - 测试验证错误处理
                "port": "not_a_number",
            }
        ]
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        expect_in("port", str(exc_info.value), '"port" in str(exc_info.value)')
        expect_in("sources.0", str(exc_info.value), '"sources.0" in str(exc_info.value)')


# ---------------------------------------------------------------------------
# 合法配置加载成功
# ---------------------------------------------------------------------------


class TestValidLoading:
    """合法配置加载测试。."""

    @staticmethod
    def test_minimal_yaml_loads(tmp_path: Path) -> None:
        """验证最小配置能成功加载。."""
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        p = _write_yaml(tmp_path, _minimal_app_yaml())
        app = App.from_yaml(str(p))
        expect_in("default", app.peers.all(), '"default" in app.peers.all()')
        expect_equal(len(app.sources), 1, "len(app.sources) == 1")

    @staticmethod
    def test_pillars_topic_router_enabled_default(tmp_path: Path) -> None:
        """验证 topic_router 启用时正确安装。.

        Raises:
            AssertionError: topic_router 未安装.
        """
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        body["app"]["pillars"] = {"topic_router": {"enabled": True}}
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        # App 默认就装了 topic_router,所以 enabled=True 时仍然有
        if app.container.topic is None:
            msg = "topic_router should be installed"
            raise AssertionError(msg)

    @staticmethod
    def test_pillars_topic_router_disabled_uninstalls(tmp_path: Path) -> None:
        """验证 topic_router 禁用时被卸载。."""
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        body = _minimal_app_yaml()
        body["app"]["pillars"] = {"topic_router": {"enabled": False}}
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        # enabled=False → 卸载默认 topic_router
        expect_is_none(app.container.topic, "app.container.topic is None")

    @staticmethod
    def test_pillars_omitted_keeps_default(tmp_path: Path) -> None:
        """验证省略 pillars 时保留默认实现。.

        Raises:
            AssertionError: topic_router 未保留.
        """
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        p = _write_yaml(tmp_path, _minimal_app_yaml())
        app = App.from_yaml(str(p))
        if app.container.topic is None:
            msg = "topic_router should be kept by default"
            raise AssertionError(msg)


# ---------------------------------------------------------------------------
# Error message 包含 loc 路径
# ---------------------------------------------------------------------------


class TestConfigLoadError:
    """ConfigLoadError 测试。."""

    @staticmethod
    def test_error_message_has_header() -> None:
        """验证错误消息包含配置路径。."""
        from pydantic import (  # ruff:ignore[import-outside-top-level] - 测试隔离需要
            ValidationError,
        )

        from app.config_loader import (  # ruff:ignore[import-outside-top-level] - 测试隔离需要
            ConfigLoadError,
        )

        # 构造一个最小的 ValidationError
        try:
            from app.schemas import (  # ruff:ignore[import-outside-top-level] - 测试隔离需要
                AppConfig,
            )

            AppConfig.model_validate({"peers": [{"kind": "bot"}]})
        except ValidationError as e:
            err = ConfigLoadError("test.yaml", e)
            expect_in("配置加载失败: test.yaml", str(err), '"配置加载失败: test.yaml" in str(err)')
            expect_in(".", str(err), '"." in str(err)')
        else:
            pytest.fail("expected ValidationError")


__all__ = [
    "TestConfigLoadError",
    "TestValidLoading",
    "TestValidationErrors",
]
