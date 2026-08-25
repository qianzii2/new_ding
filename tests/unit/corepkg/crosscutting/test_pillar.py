# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Container 组合根测试：install / uninstall / require / 白名单校验.

覆盖应测项: E14-E17

测试策略:
- 纯逻辑测试，无 IO 依赖
- 正向断言：正确安装/卸载/查询
- 反向断言：未知 pillar 名被拒绝、核心字段不可覆盖
- 状态验证：安装后 PillarContext 正确注入
"""

from __future__ import annotations

from typing import Any

import pytest

from corepkg.crosscutting.pillar import Container
from corepkg.runtime.event import EventBus
from corepkg.runtime.peer import PeerRegistry


# ---- 测试 pillar 实现 ----

class _FakeGuard:
    """实现 GuardPillar 的最小实现."""

    def __init__(self) -> None:
        self.context: PillarContext | None = None
        self.checked: list[Any] = []

    def check(self, env: Any) -> tuple[bool, str | None]:
        self.checked.append(env)
        return True, None

    def apply_config(self, **kwargs: Any) -> None:
        pass


class _FakeAutoInjectable:
    """实现 AutoInjectable 协议的 pillar."""

    def __init__(self) -> None:
        self.context: PillarContext | None = None

    def inject_context(self, ctx: PillarContext) -> None:
        self.context = ctx


class _FakeTrace:
    """实现 TracePillar 的最小实现."""

    def begin(self, env: Any) -> str:
        return "trace-1"

    def record(self, trace_id: str, **kw: Any) -> None:
        pass

    def end(self, trace_id: str) -> None:
        pass


# ---- Fixtures ----

@pytest.fixture
async def container() -> Container:
    """Container 含已启动的 EventBus."""
    bus = EventBus()
    await bus.start()
    peers = PeerRegistry()
    c = Container(bus=bus, peers=peers)
    yield c
    await bus.stop()


# ---- 测试 ----

class TestContainerInstall:
    """Container.install() — 安装 pillar."""

    @pytest.mark.asyncio
    async def test_install_guard(self, container: Container) -> None:
        """安装 guard pillar 后可通过 container.guard 访问."""
        guard = _FakeGuard()
        container.install(guard=guard)
        assert container.guard is guard, "container.guard 应为安装的 guard"
        # 反向断言: 不是 None
        assert container.guard is not None

    @pytest.mark.asyncio
    async def test_install_auto_injects_context(self, container: Container) -> None:
        """install 自动调用 inject_context 注入 PillarContext."""
        pillar = _FakeAutoInjectable()
        container.install(guard=pillar)
        assert pillar.context is not None, "inject_context 应被调用"
        assert pillar.context.bus is container.bus, "PillarContext.bus 应为 container.bus"
        assert pillar.context.peers is container.peers, "PillarContext.peers 应为 container.peers"
        # 反向断言: deps 不为 None
        assert pillar.context.deps is not None

    @pytest.mark.asyncio
    async def test_install_trace_updates_context(self, container: Container) -> None:
        """先安装 trace 再安装 guard 时，guard 的 PillarContext.trace 不为 None."""
        trace = _FakeTrace()
        container.install(trace=trace)
        guard = _FakeAutoInjectable()
        container.install(guard=guard)
        assert guard.context is not None
        assert guard.context.trace is trace, "PillarContext.trace 应为已安装的 trace"
        # 反向断言: trace 不是默认值 None
        assert guard.context.trace is not None

    @pytest.mark.asyncio
    async def test_install_unknown_pillar_rejected(self, container: Container) -> None:
        """安装未知 pillar 名抛 KeyError."""
        with pytest.raises(KeyError, match="未知的 pillar"):
            container.install(unknown_pillar="x")

    @pytest.mark.asyncio
    async def test_install_core_field_rejected(self, container: Container) -> None:
        """安装 handlers/bus 等核心字段名抛 KeyError."""
        with pytest.raises(KeyError, match="未知的 pillar"):
            container.install(handlers="x")

    @pytest.mark.asyncio
    async def test_install_multiple_pillars(self, container: Container) -> None:
        """一次安装多个 pillar."""
        guard = _FakeGuard()
        trace = _FakeTrace()
        container.install(guard=guard, trace=trace)
        assert container.guard is guard
        assert container.trace is trace
        # 反向断言: 未安装的 pillar 为 None
        assert container.audit is None
        assert container.classifier is None


class TestContainerUninstall:
    """Container.uninstall() — 卸载 pillar."""

    @pytest.mark.asyncio
    async def test_uninstall_clears_to_none(self, container: Container) -> None:
        """卸载后 container.guard 为 None."""
        container.install(guard=_FakeGuard())
        assert container.guard is not None
        container.uninstall("guard")
        assert container.guard is None, "卸载后 guard 应为 None"

    @pytest.mark.asyncio
    async def test_uninstall_none_is_noop(self, container: Container) -> None:
        """卸载未安装的 pillar 是 no-op."""
        container.uninstall("guard")  # 不应抛异常
        # 反向断言: guard 仍然是 None
        assert container.guard is None

    @pytest.mark.asyncio
    async def test_uninstall_unknown_name_rejected(self, container: Container) -> None:
        """卸载未知 pillar 名抛 KeyError."""
        with pytest.raises(KeyError, match="未知的 pillar"):
            container.uninstall("unknown")


class TestContainerRequire:
    """Container.require() — 取出已安装 pillar."""

    @pytest.mark.asyncio
    async def test_require_returns_installed(self, container: Container) -> None:
        """require 返回已安装的 pillar."""
        guard = _FakeGuard()
        container.install(guard=guard)
        assert container.require("guard") is guard
        # 反向断言: require 返回的不是其他对象
        assert container.require("guard") is not None

    @pytest.mark.asyncio
    async def test_require_not_installed_raises(self, container: Container) -> None:
        """require 未安装的 pillar 抛 RuntimeError."""
        with pytest.raises(RuntimeError, match="未安装"):
            container.require("guard")


class TestContainerEdges:
    """Container 边界情况."""

    @pytest.mark.asyncio
    async def test_install_overwrites_existing(self, container: Container) -> None:
        """重复安装同名 pillar 覆盖旧值."""
        g1 = _FakeGuard()
        g2 = _FakeGuard()
        container.install(guard=g1)
        container.install(guard=g2)
        assert container.guard is g2, "后安装的应覆盖先安装的"
        # 反向断言: 不是第一个
        assert container.guard is not g1

    @pytest.mark.asyncio
    async def test_uninstall_repeated_is_noop(self, container: Container) -> None:
        """重复卸载同一 pillar 不抛异常."""
        container.install(guard=_FakeGuard())
        container.uninstall("guard")
        container.uninstall("guard")  # 不抛异常


__all__ = [
    "TestContainerEdges",
    "TestContainerInstall",
    "TestContainerRequire",
    "TestContainerUninstall",
]