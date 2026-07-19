"""Plugin manifest 测试(PR-17)。"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

from corepkg.crosscutting.plugin import PluginManifest, install_plugin, load_plugin


def _write_manifest(tmp: Path, data: dict) -> Path:
    p = tmp / "manifest.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


class TestLoadPlugin:
    def test_load_minimal_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_manifest(Path(tmp), {"name": "p"})
            m = load_plugin(p)
            assert m.name == "p"
            assert m.version == "0.0.0"
            assert m.trusted is False
            assert m.handler_modules == ()

    def test_load_full_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data = {
                "name": "demo",
                "version": "1.0.0",
                "trusted": True,
                "entry": "tests.unit.app.test_plugin_demo.handlers:register",
                "handler_modules": ["tests.unit.app.test_plugin_demo.handlers"],
                "pillar_overrides": {"trace": "core.pillars.otel_trace:trace"},
            }
            p = _write_manifest(Path(tmp), data)
            m = load_plugin(p)
            assert m.name == "demo"
            assert m.version == "1.0.0"
            assert m.trusted is True
            assert m.entry == "tests.unit.app.test_plugin_demo.handlers:register"
            assert m.handler_modules == ("tests.unit.app.test_plugin_demo.handlers",)

    def test_load_missing_file(self) -> None:
        with pytest.raises(FileNotFoundError):
            load_plugin("/nonexistent/path/manifest.json")

    def test_load_missing_name_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_manifest(Path(tmp), {})
            with pytest.raises(ValueError, match="name"):
                load_plugin(p)


class TestInstallPlugin:
    def test_install_plugin_with_cold_module(self) -> None:
        # 用磁盘上的临时 .py 文件验证 import_module 真触发了顶层代码。
        with tempfile.TemporaryDirectory() as tmp:
            plugin_dir = Path(tmp)
            (plugin_dir / "_cold_mod.py").write_text(
                "from tests.unit.app.test_plugin_demo import handlers as _h\n"
                "_h.side_effects.append('cold_loaded')\n",
                encoding="utf-8",
            )
            sys_path_added = False
            if str(plugin_dir) not in sys.path:
                sys.path.insert(0, str(plugin_dir))
                sys_path_added = True
            try:
                # 重置 demo handler 模块副作用列表(冷启动可观察)
                from tests.unit.app.test_plugin_demo import handlers as _demo
                _demo.side_effects.clear()
                m = PluginManifest(
                    name="cold",
                    version="0.1.0",
                    trusted=False,
                    handler_modules=("_cold_mod",),
                )
                fake_app = type("FakeApp", (), {
                    "register_dep": lambda self, **kw: None,
                })()
                install_plugin(fake_app, m)
                assert "cold_loaded" in _demo.side_effects
            finally:
                sys.modules.pop("_cold_mod", None)
                if sys_path_added:
                    try:
                        sys.path.remove(str(plugin_dir))
                    except ValueError:
                        pass

    def test_trusted_executes_entry(self) -> None:
        deps: dict = {}

        class FakeApp:
            def register_dep(self, **kw) -> None:
                deps.update(kw)

        m = PluginManifest(
            name="demo_trusted",
            version="0.1.0",
            trusted=True,
            handler_modules=(),
            entry="tests.unit.app.test_plugin_demo.handlers:register",
        )
        install_plugin(FakeApp(), m)
        assert deps.get("plugin_demo_marker") == "installed"

    def test_untrusted_skips_entry(self) -> None:
        called = {"flag": False}

        def fake_register(app):
            called["flag"] = True

        # 即使 entry 指向真实函数,因为 trusted=False,不应被调用
        m = PluginManifest(
            name="demo_untrusted",
            version="0.1.0",
            trusted=False,
            handler_modules=(),
            entry="tests.unit.app.test_plugin_demo.handlers:register",
        )
        install_plugin(object(), m)
        assert called["flag"] is False

    def test_invalid_handler_module_raises(self) -> None:
        from corepkg.runtime.logging import get_logger
        m = PluginManifest(
            name="bad",
            version="0.1.0",
            trusted=False,
            handler_modules=("nonexistent.module.path",),
        )
        with pytest.raises(Exception):
            install_plugin(object(), m)


class TestYamlPluginField:
    def test_app_config_has_plugins_field(self) -> None:
        from app.schemas import AppConfig
        cfg = AppConfig()
        assert cfg.plugins == []
        cfg2 = AppConfig(plugins=["a.json", "b.json"])
        assert cfg2.plugins == ["a.json", "b.json"]
