# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Container pillar 并发安装测试.

覆盖: install/uninstall pillar 并发安装/卸载的竞态。
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.crosscutting.pillar import Container

pytestmark = pytest.mark.concurrency


class _MockPillar:
    """简单的 mock pillar."""

    def __init__(self, name: str = "mock") -> None:
        self.name = name

    def register(self, bus: Any) -> None:
        """Audit 类 pillar 需要的 register hook."""
        del bus


class TestContainerPillarConcurrency:
    @staticmethod
    async def test_concurrent_install_same_pillar() -> None:
        """同一 pillar 多次 install 不应 crash."""
        container = Container()
        await asyncio.gather(
            *(asyncio.to_thread(container.install, guard=_MockPillar()) for _ in range(20)),
        )
        assert container.guard is not None

    @staticmethod
    async def test_concurrent_install_different_pillars() -> None:
        """不同类型的 pillar 并发安装应互不影响."""
        container = Container()
        await asyncio.gather(
            asyncio.to_thread(container.install, guard=_MockPillar("guard")),
            asyncio.to_thread(container.install, trace=_MockPillar("trace")),
            asyncio.to_thread(container.install, audit=_MockPillar("audit")),
        )
        assert container.guard is not None
        assert container.trace is not None
        assert container.audit is not None


__all__ = [
    "TestContainerPillarConcurrency",
]
