# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Container 与 Pillar 协议的单元测试."""

from __future__ import annotations

from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.semantic import SemanticTopic
from corepkg.crosscutting.pillar import (
    Container,
    GuardPillar,
    TopicRouterPillar,
    TracePillar,
    WorkflowPillar,
)
from corepkg.runtime.event import EventBus
from corepkg.runtime.peer import PeerRegistry
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_none,
    expect_not_none,
    expect_true,
)

# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


class _FakeTrace(TracePillar):
    """测试用 TracePillar 实现."""

    def __init__(self) -> None:
        self._traces: dict[str, Envelope] = {}
        self._records: list[tuple[str, str, Any]] = []

    def begin(self, env: Envelope) -> str:
        tid = f"trace-{env.id}"
        self._traces[tid] = env
        return tid

    def record(self, trace_id: str, **kw: Any) -> None:
        kind = kw.get("kind", "unknown")
        self._records.append((trace_id, kind, kw))

    def end(self, trace_id: str) -> None:
        self._traces.pop(trace_id, None)


class _FakeGuard(GuardPillar):
    """测试用 GuardPillar 实现."""

    def __init__(
        self,
        allowed: bool = True,
        reason: str | None = "test_rejection",
    ) -> None:
        self._allowed = allowed
        self._reason = reason
        self._checks: list[Envelope] = []

    def check(self, env: Envelope) -> tuple[bool, str | None]:
        self._checks.append(env)
        if self._allowed:
            return True, None
        return False, self._reason


class _FakeTopicRouter(TopicRouterPillar):
    """测试用 TopicRouterPillar 实现."""

    def __init__(
        self,
        allowed_handlers: list[Any] | None = None,
    ) -> None:
        self._allowed = allowed_handlers
        self._resolves: list[SemanticTopic | None] = []

    def resolve(self, topic: SemanticTopic | None) -> list[Any] | None:
        self._resolves.append(topic)
        return self._allowed


class _FakeWorkflow(WorkflowPillar):
    """测试用 WorkflowPillar 实现."""

    def __init__(self, return_intents: list[Intent] | None = None) -> None:
        self._intents = return_intents or []
        self._dispatches: list[tuple[Envelope, str]] = []

    async def dispatch_workflow(
        self,
        env: Envelope,
        workflow_name: str,
    ) -> list[Intent]:
        self._dispatches.append((env, workflow_name))
        return self._intents


def _env(
    text: str = "hello",
    type_: str = "test.event",
) -> Envelope:
    return Envelope(
        type=type_,
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name="test_bot"),
    )


# ---------------------------------------------------------------------------
# Container 基础测试
# ---------------------------------------------------------------------------


class _TestContainerBasics:
    @staticmethod
    def test_default_container_has_defaults() -> None:
        container = Container()
        expect_equal(type(container.bus).__name__, "_EventBus", "默认创建 EventBus")
        expect_equal(type(container.peers).__name__, "_PeerRegistry", "默认创建 PeerRegistry")
        expect_equal(type(container.handlers).__name__, "_HandlerGroup", "默认创建 HandlerGroup")
        expect_equal(container.deps, {}, "默认 deps 为空字典")
        expect_none(container.trace, "trace 默认为 None")
        expect_none(container.guard, "guard 默认为 None")
        expect_none(container.topic, "topic 默认为 None")
        expect_none(container.workflow, "workflow 默认为 None")
        expect_none(container.classifier, "classifier 默认为 None")

    @staticmethod
    def test_container_with_custom_bus() -> None:
        bus = EventBus()
        container = Container(bus=bus)
        expect_is(container.bus, bus, "使用传入的 EventBus")

    @staticmethod
    def test_container_with_custom_peers() -> None:
        peers = PeerRegistry()
        container = Container(peers=peers)
        expect_is(container.peers, peers, "使用传入的 PeerRegistry")


# ---------------------------------------------------------------------------
# Container.install() 测试
# ---------------------------------------------------------------------------


class _TestContainerInstall:
    @staticmethod
    def test_install_trace_pillar() -> None:
        container = Container()
        trace = _FakeTrace()
        container.install(trace=trace)
        expect_is(container.trace, trace, "trace 已安装")

    @staticmethod
    def test_install_guard_pillar() -> None:
        container = Container()
        guard = _FakeGuard()
        container.install(guard=guard)
        expect_is(container.guard, guard, "guard 已安装")

    @staticmethod
    def test_install_multiple_pillars() -> None:
        container = Container()
        trace = _FakeTrace()
        guard = _FakeGuard()
        container.install(trace=trace, guard=guard)
        expect_is(container.trace, trace, "trace 已安装")
        expect_is(container.guard, guard, "guard 已安装")

    @staticmethod
    def test_install_unknown_pillar_raises() -> None:
        container = Container()
        with pytest.raises(KeyError, match="unknown"):
            container.install(unknown_pillar="value")

    @staticmethod
    def test_install_topic_router() -> None:
        container = Container()
        router = _FakeTopicRouter()
        container.install(topic=router)
        expect_is(container.topic, router, "topic 已安装")

    @staticmethod
    def test_install_workflow() -> None:
        container = Container()
        workflow = _FakeWorkflow()
        container.install(workflow=workflow)
        expect_is(container.workflow, workflow, "workflow 已安装")

    @staticmethod
    def test_install_classifier() -> None:
        container = Container()
        # classifier 是任意对象，这里用 _FakeTrace 模拟
        classifier = _FakeTrace()
        container.install(classifier=classifier)
        expect_is(container.classifier, classifier, "classifier 已安装")


# ---------------------------------------------------------------------------
# Container.uninstall() 测试
# ---------------------------------------------------------------------------


class _TestContainerUninstall:
    @staticmethod
    def test_uninstall_trace() -> None:
        container = Container()
        trace = _FakeTrace()
        container.install(trace=trace)
        expect_not_none(container.trace, "trace 已安装")

        container.uninstall("trace")
        expect_none(container.trace, "trace 已卸载")

    @staticmethod
    def test_uninstall_multiple() -> None:
        container = Container()
        trace = _FakeTrace()
        guard = _FakeGuard()
        container.install(trace=trace, guard=guard)

        container.uninstall("trace", "guard")
        expect_none(container.trace, "trace 已卸载")
        expect_none(container.guard, "guard 已卸载")

    @staticmethod
    def test_uninstall_unknown_raises() -> None:
        container = Container()
        with pytest.raises(KeyError, match="unknown"):
            container.uninstall("unknown")

    @staticmethod
    def test_uninstall_none_pillar_is_noop() -> None:
        container = Container()
        # 未安装的 pillar 卸载是 noop
        container.uninstall("trace")
        expect_none(container.trace, "卸载不存在的 pillar 是 noop")


# ---------------------------------------------------------------------------
# Container.require() 测试
# ---------------------------------------------------------------------------


class _TestContainerRequire:
    @staticmethod
    def test_require_installed_pillar() -> None:
        container = Container()
        trace = _FakeTrace()
        container.install(trace=trace)

        result = container.require("trace")
        expect_is(result, trace, "require 返回已安装的 pillar")

    @staticmethod
    def test_require_uninstalled_pillar_raises() -> None:
        container = Container()
        with pytest.raises(RuntimeError, match="未安装"):
            container.require("trace")

    @staticmethod
    def test_require_guard() -> None:
        container = Container()
        guard = _FakeGuard()
        container.install(guard=guard)

        result = container.require("guard")
        expect_is(result, guard, "require 返回已安装的 guard")


# ---------------------------------------------------------------------------
# Container handlers 集成测试
# ---------------------------------------------------------------------------


class _TestContainerHandlersIntegration:
    @staticmethod
    def test_handlers_accessible_after_install() -> None:
        container = Container()
        # handlers 应该在 __post_init__ 后可用
        expect_not_none(container.handlers, "handlers 已初始化")
        expect_equal(len(container.handlers), 0, "初始无 handler")

    @staticmethod
    def test_handlers_share_container_bus() -> None:
        container = Container()
        # HandlerGroup 使用 container.bus
        expect_is(container.handlers.bus, container.bus, "共享 EventBus")


# ---------------------------------------------------------------------------
# GuardPillar 协议测试
# ---------------------------------------------------------------------------


class _TestGuardPillarProtocol:
    @staticmethod
    def test_guard_allows() -> None:
        guard = _FakeGuard(allowed=True)
        env = _env()
        allowed, reason = guard.check(env)
        expect_true(allowed, "允许通过")
        expect_none(reason, "无拒绝原因")

    @staticmethod
    def test_guard_rejects() -> None:
        guard = _FakeGuard(allowed=False, reason="rate_limited")
        env = _env()
        allowed, reason = guard.check(env)
        expect_true(not allowed, "拒绝通过")
        expect_equal(reason, "rate_limited", "拒绝原因正确")

    @staticmethod
    def test_guard_records_checked_envelopes() -> None:
        guard = _FakeGuard()
        env1 = _env(text="first")
        env2 = _env(text="second")
        guard.check(env1)
        guard.check(env2)
        expect_equal(len(guard._checks), 2, "记录了两次检查")
        expect_equal(guard._checks[0].text, "first", "第一个 envelope")


# ---------------------------------------------------------------------------
# TopicRouterPillar 协议测试
# ---------------------------------------------------------------------------


class _TestTopicRouterPillarProtocol:
    @staticmethod
    def test_topic_router_resolves_topic() -> None:
        router = _FakeTopicRouter(allowed_handlers=["handler1"])
        topic = SemanticTopic(kind="intent", version=1, action="order.create")
        result = router.resolve(topic)
        expect_equal(result, ["handler1"], "返回允许的 handler 列表")

    @staticmethod
    def test_topic_router_returns_none() -> None:
        router = _FakeTopicRouter(allowed_handlers=None)
        topic = SemanticTopic(kind="intent", version=1, action="order.create")
        result = router.resolve(topic)
        expect_none(result, "返回 None 表示不参与路由")

    @staticmethod
    def test_topic_router_resolves_none_topic() -> None:
        router = _FakeTopicRouter(allowed_handlers=["default_handler"])
        result = router.resolve(None)
        expect_equal(len(router._resolves), 1, "记录了一次 resolve")
        expect_none(router._resolves[0], "resolve 传入 None topic")


# ---------------------------------------------------------------------------
# TracePillar 协议测试
# ---------------------------------------------------------------------------


class _TestTracePillarProtocol:
    @staticmethod
    def test_trace_begin_and_record() -> None:
        trace = _FakeTrace()
        env = _env()
        tid = trace.begin(env)
        expect_equal(tid, f"trace-{env.id}", "返回 trace id")

        trace.record(tid, kind="test", data="value")
        expect_equal(len(trace._records), 1, "记录了一条事件")
        expect_equal(trace._records[0][0], tid, "trace id 正确")
        expect_equal(trace._records[0][1], "test", "kind 正确")

    @staticmethod
    def test_trace_end_clears() -> None:
        trace = _FakeTrace()
        env = _env()
        tid = trace.begin(env)
        expect_true(tid in trace._traces, "trace 已创建")

        trace.end(tid)
        expect_true(tid not in trace._traces, "trace 已清除")


# ---------------------------------------------------------------------------
# WorkflowPillar 协议测试
# ---------------------------------------------------------------------------


class _TestWorkflowPillarProtocol:
    @staticmethod
    @pytest.mark.asyncio
    async def test_workflow_dispatch_returns_intents() -> None:
        intent = send_text("hello", target=None)
        workflow = _FakeWorkflow(return_intents=[intent])
        env = _env()

        result = await workflow.dispatch_workflow(env, "test_workflow")
        expect_equal(result, [intent], "返回预期的 intents")
        expect_equal(len(workflow._dispatches), 1, "记录了一次 dispatch")
        expect_equal(workflow._dispatches[0][0], env, "传入正确的 env")
        expect_equal(workflow._dispatches[0][1], "test_workflow", "传入正确的 workflow_name")

    @staticmethod
    @pytest.mark.asyncio
    async def test_workflow_dispatch_empty_intents() -> None:
        workflow = _FakeWorkflow(return_intents=[])
        env = _env()

        result = await workflow.dispatch_workflow(env, "empty_workflow")
        expect_equal(result, [], "返回空 intents")


# ---------------------------------------------------------------------------
# 集成测试
# ---------------------------------------------------------------------------


class _TestContainerIntegration:
    @staticmethod
    def test_full_pillar_lifecycle() -> None:
        """测试 pillars 的完整生命周期：安装、使用、卸载."""
        container = Container()

        # 安装
        trace = _FakeTrace()
        guard = _FakeGuard()
        router = _FakeTopicRouter(allowed_handlers=["h1"])
        workflow = _FakeWorkflow()

        container.install(trace=trace, guard=guard, topic=router, workflow=workflow)

        # 验证安装
        expect_is(container.trace, trace)
        expect_is(container.guard, guard)
        expect_is(container.topic, router)
        expect_is(container.workflow, workflow)

        # 卸载
        container.uninstall("trace", "guard")

        # 验证卸载
        expect_none(container.trace)
        expect_none(container.guard)
        expect_not_none(container.topic)  # 未卸载
        expect_not_none(container.workflow)  # 未卸载

    @staticmethod
    def test_container_handlers_initialization() -> None:
        """验证 HandlerGroup 正确初始化并共享 Container 的 bus."""
        container = Container()

        # HandlerGroup 应该在 __post_init__ 中初始化
        expect_not_none(container.handlers)
        expect_equal(container.handlers.bus, container.bus)


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestContainerBasics = _TestContainerBasics
TestContainerInstall = _TestContainerInstall
TestContainerUninstall = _TestContainerUninstall
TestContainerRequire = _TestContainerRequire
TestContainerHandlersIntegration = _TestContainerHandlersIntegration
TestGuardPillarProtocol = _TestGuardPillarProtocol
TestTopicRouterPillarProtocol = _TestTopicRouterPillarProtocol
TestTracePillarProtocol = _TestTracePillarProtocol
TestWorkflowPillarProtocol = _TestWorkflowPillarProtocol
TestContainerIntegration = _TestContainerIntegration
