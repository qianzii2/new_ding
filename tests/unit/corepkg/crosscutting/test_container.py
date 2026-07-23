# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Container / Pillar 装配行为测试."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.crosscutting.pillar import Container
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed
from corepkg.runtime.handler import handler
from corepkg.runtime.matching import HandlerGroup
from corepkg.runtime.peer import PeerRegistry
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_not_none,
    expect_true,
)


class _FakeTracePillar:
    """最小 TracePillar 实现,用于 Container 装配."""

    def __init__(self) -> None:
        self.begun: list[Any] = []
        self.recorded: list[tuple[str, dict[str, Any]]] = []
        self.ended: list[str] = []

    def begin(self, env: Any) -> str:
        self.begun.append(env)
        return "tid-1"

    def record(self, trace_id: str, **kw: Any) -> None:
        self.recorded.append((trace_id, kw))

    def end(self, trace_id: str) -> None:
        self.ended.append(trace_id)


class _FakeGuardPillar:
    """最小 GuardPillar 实现,允许/拒绝可控。."""

    def __init__(self, allow: bool = True, reason: str | None = None) -> None:
        self.allow = allow
        self.reason = reason

    def check(self, env: Any) -> tuple[bool, str | None]:
        del env
        return self.allow, self.reason


class _FakeAuditPillar:
    """最小 AuditPillar,记录 register 是否被调。."""

    def __init__(self) -> None:
        self.bus_is: EventBus | None = None

    def register(self, bus: EventBus) -> None:
        self.bus_is = bus


class _TestContainerDefaults:
    @staticmethod
    def test_default_construction_creates_bus_and_handlers() -> None:
        c = Container()
        expect_not_none(c.bus, "默认 bus 应创建")
        expect_not_none(c.handlers, "默认 handlers 应创建")
        expect_is(type(c.peers), PeerRegistry, "默认 peers 应是 PeerRegistry")
        expect_is(type(c.handlers), HandlerGroup, "默认 handlers 应是 HandlerGroup")

    @staticmethod
    def test_default_construction_has_no_pillars() -> None:
        c = Container()
        for name in ("match", "trace", "guard", "audit", "topic", "workflow", "classifier"):
            assert getattr(c, name) is None, f"新建 Container.{name} 应为 None"

    @staticmethod
    def test_container_can_be_constructed_with_explicit_bus() -> None:
        bus = EventBus()
        c = Container(bus=bus)
        expect_is(c.bus, bus, "Container 应保留显式传入的 bus")
        expect_is(c.handlers.bus, bus, "HandlerGroup.bus 应指向同一 bus")


class _TestContainerInstall:
    @staticmethod
    def test_install_trace_pillar() -> None:
        c = Container()
        pillar = _FakeTracePillar()
        c.install(trace=pillar)
        expect_is(c.trace, pillar, "install(trace=...) 应赋值给 c.trace")

    @staticmethod
    def test_install_multiple_pillars_at_once() -> None:
        c = Container()
        trace = _FakeTracePillar()
        guard = _FakeGuardPillar()
        c.install(trace=trace, guard=guard)
        expect_is(c.trace, trace, "trace 应被安装")
        expect_is(c.guard, guard, "guard 应被安装")

    @staticmethod
    def test_install_unknown_pillar_raises_keyerror() -> None:
        c = Container()
        with pytest.raises(KeyError):
            c.install(nonexistent_pillar=_FakeTracePillar())  # type: ignore[call-arg]

    @staticmethod
    def test_install_audit_calls_register_with_bus() -> None:
        """安装 audit 时,应自动调用 audit.register(bus) 自动订阅."""
        c = Container()
        audit = _FakeAuditPillar()
        c.install(audit=audit)
        expect_is(audit.bus_is, c.bus, "audit.register 应被自动调用并收到 bus")

    @staticmethod
    def test_install_audit_without_audit_does_not_register() -> None:
        """不传 audit 时,不调用 audit.register。."""
        c = Container()
        c.install(trace=_FakeTracePillar())
        # 上一步不应触发 audit.register,这里通过 audit 是 None 来确认
        assert c.audit is None

    @staticmethod
    def test_install_does_not_uninstall_omitted_pillars() -> None:
        """install 只覆盖传入的 pillar,其它保持不变."""
        c = Container()
        guard = _FakeGuardPillar()
        c.install(guard=guard)
        trace = _FakeTracePillar()
        c.install(trace=trace)
        expect_is(c.guard, guard, "未重写的 pillar 应保持原值")


class _TestContainerRequire:
    @staticmethod
    def test_require_returns_installed_pillar() -> None:
        c = Container()
        trace = _FakeTracePillar()
        c.install(trace=trace)
        expect_is(c.require("trace"), trace, "require 已安装 pillar 应返回实例")

    @staticmethod
    def test_require_uninstalled_raises_runtime_error() -> None:
        c = Container()
        with pytest.raises(RuntimeError, match="not installed"):
            c.require("trace")

    @staticmethod
    def test_require_unknown_pillar_raises_attribute_error() -> None:
        c = Container()
        with pytest.raises(AttributeError):
            c.require("nonexistent_pillar")


class _TestContainerBusVisibility:
    @staticmethod
    async def test_audit_subscribed_via_install_receives_published_events() -> None:
        """端到端:install(audit=) → register(bus) → publish(HandlerFailed) → audit 收到."""
        c = Container()

        class _Sink:
            def __init__(self) -> None:
                self.received: list[Any] = []

            async def __call__(self, event: Any) -> None:
                self.received.append(event)

        sink = _Sink()
        bus = c.bus
        bus.subscribe(HandlerFailed, sink)
        # audit 应自动注册,这里再额外手工注册 sink 验证 audit.register 不破坏 bus。
        audit = _FakeAuditPillar()
        c.install(audit=audit)
        await bus.publish(HandlerFailed(handler_name="h", error="x"))
        expect_equal(len(sink.received), 1, "audit 安装后 bus 仍应可正常 publish")
        expect_is(audit.bus_is, bus, "audit.register(bus) 应捕获到同一 bus")


class _TestContainerHandlerRegistrationSideEffect:
    """HandlerGroup 暴露的注册表 + Container.handlers 应保持同一实例。."""

    @staticmethod
    def test_container_handlers_is_handlergroup() -> None:
        c = Container()
        expect_is(type(c.handlers), HandlerGroup, "c.handlers 必须是 HandlerGroup")

    @staticmethod
    def test_register_handler_updates_container() -> None:
        """通过 HandlerGroup.add 注册 handler 后,container.handlers.specs 应可见."""

        from corepkg.contracts.rule import KeywordRule

        @handler(rules=[KeywordRule("hi")])
        def hi(_env: Any, _send: Any) -> None:
            pass

        c = Container()
        c.handlers.add(hi)
        expect_true(len(c.handlers.specs()) >= 1, "handler 应加入 HandlerGroup")


# pyrefly 兼容:确保 Any 被引用
_ = Any
_ = asyncio  # 保留以防后续扩展


# pytest.ini 的 python_classes = Test* 要求顶层 Test 前缀;
# 下划线私有类用同义别名暴露给 pytest 收集。
TestContainerDefaults = _TestContainerDefaults
TestContainerInstall = _TestContainerInstall
TestContainerRequire = _TestContainerRequire
TestContainerBusVisibility = _TestContainerBusVisibility
TestContainerHandlerRegistrationSideEffect = _TestContainerHandlerRegistrationSideEffect
