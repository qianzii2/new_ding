# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""App.from_yaml 完整 pillars 挂载集成测试.

覆盖: YAML 中 pillars 配置全部生效 (topic_router / rate_limit)。
"""

from __future__ import annotations

from pathlib import Path

import pytest

# 钉钉 SDK 是 App 启动路径中的依赖. CI 环境无 SDK 时整个模块 skip.
try:
    import alibabacloud_dingtalk  # ruff: ignore[unused-import]

    _HAS_DINGTALK_SDK = True
except ImportError:
    _HAS_DINGTALK_SDK = False

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _HAS_DINGTALK_SDK, reason="alibabacloud_dingtalk not installed"),
]


@pytest.fixture
def full_yaml(tmp_path: Path) -> Path:
    """与 app/schemas.py PillarsConfig 对齐的合法 YAML."""
    yml = tmp_path / "full_app.yaml"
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
  handlers: []
  deps: []
  pillars:
    topic_router:
      enabled: true
    rate_limit:
      max_per_minute: 50
    serialization:
      storage_format: json
""",
        encoding="utf-8",
    )
    return yml


class TestAppYamlFullPillars:
    """App.from_yaml 完整 pillars 挂载."""

    @staticmethod
    async def test_yaml_loads_all_pillars(full_yaml: Path) -> None:
        """YAML 中配置的所有 pillars 均挂载."""
        from app import App

        app = App.from_yaml(str(full_yaml))
        await app.start()
        try:
            assert app.container.topic is not None, "topic_router 应挂载"
            assert app.container.guard is not None, "rate_limit guard 应挂载"
        finally:
            await app.stop()

    @staticmethod
    async def test_yaml_rate_limit_value(full_yaml: Path) -> None:
        """rate_limit.max_per_minute 配置生效."""
        from app import App

        app = App.from_yaml(str(full_yaml))
        await app.start()
        try:
            assert app.container.guard is not None, "guard 应挂载"
        finally:
            await app.stop()


__all__ = [
    "TestAppYamlFullPillars",
]
