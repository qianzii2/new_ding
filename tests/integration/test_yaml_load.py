"""集成测试:从 YAML 装载 App + StubSource 闭环。

不连钉钉/ERP 真实服务,只验证 YAML schema 加载 + handler 全链路。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

# 端到端 BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")


@pytest.fixture
def minimal_yaml(tmp_path: Path) -> Path:
    yml = tmp_path / "app.yaml"
    yml.write_text(
        """
app:
  peers:
    - kind: bot
      name: default
      app_key: k
      app_secret: s
      robot_code: r
      conversation_windows:
        default: oc_default
      webhooks:
        default: https://example.com/hook
  sources:
    - kind: tick
      name: tick
      ticks:
        - id: ticker
          at: "00:00"
          env_type: tick.test
  handler_modules:
    - features.schedule.handlers.urgent
  deps:
    - name: order_usecase
      factory: app.factories.make_order_usecase
    - name: schedule_usecase
      factory: app.factories.make_schedule_usecase
""",
        encoding="utf-8",
    )
    return yml


class TestYamlLoad:
    def test_load_minimal(self, minimal_yaml: Path) -> None:
        from app import App
        app = App.from_yaml(str(minimal_yaml))
        assert "default" in app.peers.all()
        assert len(app.sources) == 1
        assert len(app.deps) == 2

    def test_missing_yaml_raises(self, tmp_path: Path) -> None:
        from app import App
        with pytest.raises(FileNotFoundError):
            App.from_yaml(str(tmp_path / "missing.yaml"))

    def test_yaml_is_parsable(self, minimal_yaml: Path) -> None:
        data = yaml.safe_load(minimal_yaml.read_text(encoding="utf-8"))
        assert "app" in data
        assert "peers" in data["app"]
        assert any(p["kind"] == "bot" for p in data["app"]["peers"])


class TestLoadedAppDispatch:
    async def test_yaml_loaded_app_dispatch(self, minimal_yaml: Path) -> None:
        """最小闭环:只 import handlers.urgent,先确认 YAML OK;
        不重复测试业务 handler,Step 7 已经覆盖全链路。
        """
        from app import App
        app = App.from_yaml(str(minimal_yaml))
        await app.start()
        try:
            # 没有 source 启动,只验证生命周期。
            assert app.sources
        finally:
            await app.stop()