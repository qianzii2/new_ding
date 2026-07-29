# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""集成测试:从 YAML 装载 App + StubSource 闭环。.

不连钉钉/ERP 真实服务,只验证 YAML schema 加载 + handler 全链路。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml

from tests.integration.asserts import expect_equal, expect_in, expect_true

if TYPE_CHECKING:
    from pathlib import Path

# 端到端 BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

# 标记 integration,使 ``pytest -m integration`` 能选到。
# 历史教训:本目录其他 7 个文件都在 ``__init__`` 或模块顶声明了 marker,
# 只有本文件与 ``test_yaml_schema.py`` 漏了,导致 ``pytest -m integration``
# 实际少收 7 个用例。补齐后与 ``pytest.ini::markers`` 中的 ``integration``
# 一致。
pytestmark = pytest.mark.integration


@pytest.fixture
def minimal_yaml(tmp_path: Path) -> Path:
    """创建最小化的 YAML 配置用于测试。.

    Args:
        tmp_path: pytest 提供的临时路径.

    Returns:
        YAML 文件路径.
    """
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
  handlers:
    - features.schedule.handlers.urgent:urgent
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
    """YAML 加载测试."""

    @staticmethod
    def test_load_minimal(minimal_yaml: Path) -> None:
        """验证最小化 YAML 配置能正常加载."""
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        app = App.from_yaml(str(minimal_yaml))
        expect_in("default", app.peers.all(), '"default" in app.peers.all()')
        expect_equal(len(app.sources), 1, "len(app.sources) == 1")
        expect_equal(len(app.deps), 2, "len(app.deps) == 2")

    @staticmethod
    def test_missing_yaml_raises(tmp_path: Path) -> None:
        """验证不存在的 YAML 文件会抛出 FileNotFoundError."""
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        with pytest.raises(FileNotFoundError):
            App.from_yaml(str(tmp_path / "missing.yaml"))

    @staticmethod
    def test_yaml_is_parsable(minimal_yaml: Path) -> None:
        """验证 YAML 文件可被正确解析."""
        data = yaml.safe_load(minimal_yaml.read_text(encoding="utf-8"))
        expect_in("app", data, '"app" in data')
        expect_in("peers", data["app"], '"peers" in data["app"]')
        expect_true(
            any(p["kind"] == "bot" for p in data["app"]["peers"]),
            'any(p["kind"] == "bot" for p in data["app"]["peers"])',
        )


class TestLoadedAppDispatch:
    """YAML 加载后 App 分发测试."""

    @staticmethod
    async def test_yaml_loaded_app_dispatch(minimal_yaml: Path) -> None:
        """最小闭环:只 import handlers.urgent,先确认 YAML OK.

        不重复测试业务 handler,Step 7 已经覆盖全链路。
        """
        from app import App  # ruff:ignore[import-outside-top-level] - 测试隔离需要

        app = App.from_yaml(str(minimal_yaml))
        await app.start()
        try:
            # 没有 source 启动,只验证生命周期。
            expect_true(app.sources, "app.sources")
        finally:
            await app.stop()
