# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""tests/unit/conftest - 给 unit 测试加 root path + 单元测试共用 fixture."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corepkg.runtime.event import EventBus
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.source import StubSink, StubSource


@pytest.fixture
def empty_bus() -> EventBus:
    """空 EventBus fixture.

    Returns:
        新建的 EventBus 实例.
    """
    return EventBus()


@pytest.fixture
def empty_peer_registry() -> PeerRegistry:
    """空 PeerRegistry fixture.

    Returns:
        新建的 PeerRegistry 实例.
    """
    return PeerRegistry()


@pytest.fixture
def stub_sink() -> StubSink:
    """空 StubSink fixture.

    Returns:
        新建的 StubSink 实例.
    """
    return StubSink()


@pytest.fixture
def stub_source_factory() -> type[StubSource]:
    """StubSource 类 fixture.

    Returns:
        StubSource 类本身.
    """
    return StubSource
