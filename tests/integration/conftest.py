# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""integration test 共用 fixture。."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def tmp_yaml_dir() -> Path:
    """创建临时 YAML 目录.

    Yields:
        临时目录路径.
    """
    with tempfile.TemporaryDirectory(prefix="new_ding_yaml_") as d:
        yield Path(d)


@pytest.fixture
def sample_yaml(tmp_yaml_dir: Path) -> Path:
    """创建包含最小配置的示例 YAML 文件.

    Args:
        tmp_yaml_dir: 临时目录路径.

    Returns:
        YAML 文件路径.
    """
    p = tmp_yaml_dir / "app.yaml"
    p.write_text(
        "app:\n  peers: []\n  sources: []\n  handler_modules: []\n  deps: []\n",
        encoding="utf-8",
    )
    return p
