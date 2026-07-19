"""YAML pydantic schema 验证测试。"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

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
            "peers": [{
                "kind": "bot",
                "name": "default",
                "app_key": "k",
                "app_secret": "s",
                "robot_code": "r",
                "conversation_windows": {"default": "oc"},
                "webhooks": {"default": "https://example.com/hook"},
            }],
            "sources": [{
                "kind": "tick",
                "name": "tick",
                "ticks": [{"id": "t1", "at": "00:00"}],
            }],
            "handler_modules": [],
            "deps": [],
        },
    }


# ---------------------------------------------------------------------------
# Schema 校验失败含字段路径
# ---------------------------------------------------------------------------

class TestValidationErrors:
    def test_missing_app_key_reports_field_path(self, tmp_path: Path) -> None:
        from app import App, ConfigLoadError
        body = _minimal_app_yaml()
        del body["app"]["peers"][0]["app_key"]
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        # pydantic discriminated union 把子类型 tag 加进 loc
        assert "app_key" in str(exc_info.value)
        assert "peers.0" in str(exc_info.value)
        assert "Field required" in str(exc_info.value)

    def test_missing_source_ws_url_reports_field_path(self, tmp_path: Path) -> None:
        from app import App, ConfigLoadError
        body = _minimal_app_yaml()
        body["app"]["sources"] = [{"kind": "erp_client", "name": "erp"}]
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        assert "ws_url" in str(exc_info.value)
        assert "sources.0" in str(exc_info.value)

    def test_wrong_kind_rejected(self, tmp_path: Path) -> None:
        from app import App, ConfigLoadError
        body = _minimal_app_yaml()
        body["app"]["peers"][0]["kind"] = "wechat"
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        assert "peers.0" in str(exc_info.value)
        assert "wechat" in str(exc_info.value)

    def test_extra_field_rejected(self, tmp_path: Path) -> None:
        from app import App, ConfigLoadError
        body = _minimal_app_yaml()
        body["app"]["peers"][0]["unknown_field"] = "x"
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        assert "unknown_field" in str(exc_info.value)

    def test_int_port_string_rejected(self, tmp_path: Path) -> None:
        from app import App, ConfigLoadError
        body = _minimal_app_yaml()
        body["app"]["sources"] = [{
            "kind": "erp_server", "bind_host": "0.0.0.0", "port": "not_a_number",
        }]
        p = _write_yaml(tmp_path, body)
        with pytest.raises(ConfigLoadError) as exc_info:
            App.from_yaml(str(p))
        assert "port" in str(exc_info.value)
        assert "sources.0" in str(exc_info.value)


# ---------------------------------------------------------------------------
# 合法配置加载成功
# ---------------------------------------------------------------------------

class TestValidLoading:
    def test_minimal_yaml_loads(self, tmp_path: Path) -> None:
        from app import App
        p = _write_yaml(tmp_path, _minimal_app_yaml())
        app = App.from_yaml(str(p))
        assert "default" in app.peers.all()
        assert len(app.sources) == 1

    def test_pillars_topic_router_enabled_default(self, tmp_path: Path) -> None:
        from app import App
        body = _minimal_app_yaml()
        body["app"]["pillars"] = {"topic_router": {"enabled": True}}
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        # App 默认就装了 topic_router,所以 enabled=True 时仍然有
        assert app.container.topic is not None

    def test_pillars_topic_router_disabled_uninstalls(self, tmp_path: Path) -> None:
        from app import App
        body = _minimal_app_yaml()
        body["app"]["pillars"] = {"topic_router": {"enabled": False}}
        p = _write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        # enabled=False → 卸载默认 topic_router
        assert app.container.topic is None

    def test_pillars_omitted_keeps_default(self, tmp_path: Path) -> None:
        from app import App
        p = _write_yaml(tmp_path, _minimal_app_yaml())
        app = App.from_yaml(str(p))
        assert app.container.topic is not None


# ---------------------------------------------------------------------------
# Error message 包含 loc 路径
# ---------------------------------------------------------------------------

class TestConfigLoadError:
    def test_error_message_has_header(self) -> None:
        from app.config_loader import ConfigLoadError
        from pydantic import ValidationError
        # 构造一个最小的 ValidationError
        try:
            from app.schemas import AppConfig
            AppConfig.model_validate({"peers": [{"kind": "bot"}]})
        except ValidationError as e:
            err = ConfigLoadError("test.yaml", e)
            assert "配置加载失败: test.yaml" in str(err)
            assert "." in str(err)
        else:
            pytest.fail("expected ValidationError")


__all__ = [
    "TestValidationErrors",
    "TestValidLoading",
    "TestConfigLoadError",
]
