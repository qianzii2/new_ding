# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Plugin manifest 测试."""

from __future__ import annotations

import contextlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from app.schemas import AppYamlConfig
from corepkg.crosscutting.plugin import PluginManifest, install_plugin, load_plugin
from tests.unit.app.test_plugin_demo import handlers as demo_handlers
from tests.unit.corepkg.asserts import expect_equal, expect_false, expect_in, expect_true


def _write_manifest(tmp: Path, data: dict) -> Path:
    p = tmp / "manifest.json"
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


class _TestLoadPlugin:
    @staticmethod
    def test_load_minimal_manifest() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_manifest(Path(tmp), {"name": "p"})
            m = load_plugin(p)
            expect_equal(m.name, "p", 'm.name == "p"')
            expect_equal(m.version, "0.0.0", 'm.version == "0.0.0"')
            expect_false(m.trusted, "最小清单默认不受信任")
            expect_equal(m.handler_modules, (), "m.handler_modules == ()")

    @staticmethod
    def test_load_full_manifest() -> None:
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
            expect_equal(m.name, "demo", 'm.name == "demo"')
            expect_equal(m.version, "1.0.0", 'm.version == "1.0.0"')
            expect_true(m.trusted, "完整清单应保留受信任标志")
            expect_equal(
                m.entry,
                "tests.unit.app.test_plugin_demo.handlers:register",
                'm.entry == "tests.unit.app.test_plugin_demo.handlers:register"',
            )
            expect_equal(
                m.handler_modules,
                ("tests.unit.app.test_plugin_demo.handlers",),
                'm.handler_modules == ("tests.unit.app.test_plugin_demo.handlers",)',
            )

    @staticmethod
    def test_load_missing_file() -> None:
        with pytest.raises(FileNotFoundError):
            load_plugin("/nonexistent/path/manifest.json")

    @staticmethod
    def test_load_missing_name_raises() -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_manifest(Path(tmp), {})
            with pytest.raises(ValueError, match="name"):
                load_plugin(p)


class _TestInstallPlugin:
    @staticmethod
    def test_install_plugin_with_cold_module() -> None:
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
                demo_handlers.side_effects.clear()
                m = PluginManifest(
                    name="cold",
                    version="0.1.0",
                    trusted=False,
                    handler_modules=("_cold_mod",),
                )
                install_plugin(object(), m)
                expect_in(
                    "cold_loaded",
                    demo_handlers.side_effects,
                    '"cold_loaded" in demo_handlers.side_effects',
                )
            finally:
                sys.modules.pop("_cold_mod", None)
                if sys_path_added:
                    with contextlib.suppress(ValueError):
                        sys.path.remove(str(plugin_dir))

    @staticmethod
    def test_trusted_executes_entry() -> None:
        deps: dict = {}

        class FakeApp:
            @staticmethod
            def register_dep(**kw: object) -> None:
                deps.update(kw)

        m = PluginManifest(
            name="demo_trusted",
            version="0.1.0",
            trusted=True,
            handler_modules=(),
            entry="tests.unit.app.test_plugin_demo.handlers:register",
        )
        install_plugin(FakeApp(), m)
        expect_equal(
            deps.get("plugin_demo_marker"),
            "installed",
            'deps.get("plugin_demo_marker") == "installed"',
        )

    @staticmethod
    def test_untrusted_skips_entry() -> None:
        called = {"flag": False}

        def fake_register(app: Any) -> None:
            del app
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
        expect_false(called["flag"], "不受信任的插件不得执行入口")

    @staticmethod
    def test_invalid_handler_module_raises() -> None:
        m = PluginManifest(
            name="bad",
            version="0.1.0",
            trusted=False,
            handler_modules=("nonexistent.module.path",),
        )
        with pytest.raises(ModuleNotFoundError, match="nonexistent"):
            install_plugin(object(), m)


class _TestYamlPluginField:
    @staticmethod
    def test_app_config_has_plugins_field() -> None:
        cfg = AppYamlConfig()
        expect_equal(cfg.plugins, [], "cfg.plugins == []")
        cfg2 = AppYamlConfig(plugins=["a.json", "b.json"])
        expect_equal(cfg2.plugins, ["a.json", "b.json"], 'cfg2.plugins == ["a.json", "b.json"]')


TestInstallPlugin = _TestInstallPlugin
TestLoadPlugin = _TestLoadPlugin
TestYamlPluginField = _TestYamlPluginField
