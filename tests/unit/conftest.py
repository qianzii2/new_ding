"""tests/unit/conftest - 给 unit 测试加 root path + 单元测试共用 fixture。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def empty_bus():
    from corepkg.runtime.event import EventBus
    return EventBus()


@pytest.fixture
def empty_peer_registry():
    from corepkg.runtime.peer import PeerRegistry
    return PeerRegistry()


@pytest.fixture
def stub_sink():
    from corepkg.runtime.source import StubSink
    return StubSink()


@pytest.fixture
def stub_source_factory():
    from corepkg.runtime.source import StubSource
    return StubSource
