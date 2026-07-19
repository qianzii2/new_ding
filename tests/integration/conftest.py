"""integration test 共用 fixture。"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def tmp_yaml_dir() -> Path:
    with tempfile.TemporaryDirectory(prefix="new_ding_yaml_") as d:
        yield Path(d)


@pytest.fixture
def sample_yaml(tmp_yaml_dir: Path) -> Path:
    p = tmp_yaml_dir / "app.yaml"
    p.write_text(
        "app:\n"
        "  peers: []\n"
        "  sources: []\n"
        "  handler_modules: []\n"
        "  deps: []\n",
        encoding="utf-8",
    )
    return p
