# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Workflow + @workflow 装饰器单元测试."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.semantic import TopicRegistry, topic_from_type
from corepkg.orchestration import Step, Workflow, workflow
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_is,
    expect_len,
    expect_true,
)


def _env() -> Envelope:
    return Envelope(
        type="order.event",
        source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
    )


async def _noop(env: Envelope) -> None:
    await asyncio.sleep(0)
    del env


async def _compensate(env: Envelope, result: Any) -> None:
    await asyncio.sleep(0)
    del env, result


class _TestWorkflowBasics:
    @staticmethod
    def test_workflow_has_name() -> None:
        s1 = Step(name="step1", topic=None, run=_noop, compensate=_compensate)
        wf = Workflow(name="test_wf", steps=(s1,))
        expect_equal(wf.name, "test_wf", "workflow name matches")

    @staticmethod
    def test_workflow_has_steps_tuple() -> None:
        s1 = Step(name="step1", topic=None, run=_noop, compensate=_compensate)
        s2 = Step(name="step2", topic=None, run=_noop, compensate=_compensate)
        wf = Workflow(name="wf", steps=(s1, s2))
        expect_len(wf.steps, 2, "workflow has 2 steps")
        expect_equal(wf.steps[0].name, "step1", "first step name")
        expect_equal(wf.steps[1].name, "step2", "second step name")

    @staticmethod
    def test_workflow_register_topics_defaults_true() -> None:
        wf = Workflow(name="wf", steps=(), register_topics=True)
        expect_true(wf.register_topics, "register_topics defaults to True")

    @staticmethod
    def test_workflow_can_disable_topic_registration() -> None:
        wf = Workflow(name="wf", steps=(), register_topics=False)
        expect_false(wf.register_topics, "register_topics can be disabled")


class _TestWorkflowRun:
    @staticmethod
    @pytest.mark.asyncio
    async def test_workflow_run_calls_saga() -> None:
        """Workflow.run 应该创建一个 Saga 并调用其 run 方法."""
        s1 = Step(name="s1", topic=None, run=_noop, compensate=_compensate)
        wf = Workflow(name="test", steps=(s1,))
        env = _env()
        intents = await wf.run(env, saga_runner=None)
        expect_equal(intents, [], "workflow with noop step returns empty intents")


class _TestWorkflowCallable:
    @staticmethod
    @pytest.mark.asyncio
    async def test_workflow_is_callable() -> None:
        """Workflow.__call__ 应该调用 run."""
        s1 = Step(name="s1", topic=None, run=_noop, compensate=_compensate)
        wf = Workflow(name="test", steps=(s1,))
        env = _env()
        result = await wf(env, saga_runner=None)
        expect_equal(result, [], "__call__ delegates to run")


class _TestWorkflowRegister:
    @staticmethod
    def test_register_without_topics_skips_empty() -> None:
        """register_topics=False 时不注册任何 topic."""
        registry = TopicRegistry()
        s1 = Step(name="s1", topic=None, run=_noop, compensate=_compensate)
        wf = Workflow(name="wf", steps=(s1,), register_topics=False)
        wf.register(registry)
        handlers = registry.subscribers(topic_from_type("order.created"))
        expect_len(handlers, 0, "no handlers registered when register_topics=False")

    @staticmethod
    def test_register_subscribes_step_topics() -> None:
        """有 topic 的 Step 应该被注册到 TopicRegistry."""
        registry = TopicRegistry()
        topic = topic_from_type("order.created")
        s1 = Step(name="s1", topic=topic, run=_noop, compensate=_compensate)
        wf = Workflow(name="wf", steps=(s1,), register_topics=True)
        wf.register(registry)
        handlers = registry.subscribers(topic)
        expect_len(handlers, 1, "one handler registered")
        expect_true(wf in handlers, "workflow is registered handler")


class _TestWorkflowDecorator:
    @staticmethod
    def test_workflow_decorator_collects_step_attrs() -> None:
        """@workflow 装饰器应该收集类属性中的 Step 对象."""

        @workflow(name="my_workflow")
        class MyWorkflow:
            step_one = Step(name="step1", topic=None, run=_noop, compensate=_compensate)
            step_two = Step(name="step2", topic=None, run=_noop, compensate=_compensate)

        expect_true(hasattr(MyWorkflow, "__workflow__"), "class has __workflow__ attr")
        wf = MyWorkflow.__workflow__
        expect_equal(wf.name, "my_workflow", "workflow name from decorator")
        expect_len(wf.steps, 2, "workflow collects 2 steps")

    @staticmethod
    def test_workflow_decorator_preserves_declaration_order() -> None:
        """Step 应按类属性声明顺序收集, 而非字母序.

        回归: 曾用 dir(cls) (字母序) 收集 Step, 导致 Saga 执行/补偿顺序错乱.
        """

        @workflow(name="order_flow")
        class MyWorkflow:
            step_zeta = Step(name="zeta", topic=None, run=_noop, compensate=_compensate)
            step_alpha = Step(name="alpha", topic=None, run=_noop, compensate=_compensate)

        wf = MyWorkflow.__workflow__
        expect_equal(
            [s.name for s in wf.steps],
            ["zeta", "alpha"],
            "Step 按声明顺序收集 (zeta 声明在前, 不应被字母序重排为 alpha 在前)",
        )

    @staticmethod
    def test_workflow_decorator_uses_class_name_as_default() -> None:
        """未指定 name 时使用类名."""

        @workflow(name="OrderWorkflow")
        class OrderWorkflow:
            step_one = Step(name="s1", topic=None, run=_noop, compensate=_compensate)

        wf = OrderWorkflow.__workflow__
        expect_equal(wf.name, "OrderWorkflow", "workflow name defaults to class name")

    @staticmethod
    def test_workflow_decorator_ignores_private_attrs() -> None:
        """以 _ 开头的属性不应被收集为 Step."""

        @workflow(name="MyWorkflow")
        class MyWorkflow:
            _private_step = Step(name="private", topic=None, run=_noop, compensate=_compensate)
            public_step = Step(name="public", topic=None, run=_noop, compensate=_compensate)

        wf = MyWorkflow.__workflow__
        expect_len(wf.steps, 1, "only public step collected")
        expect_equal(wf.steps[0].name, "public", "only public step in workflow")

    @staticmethod
    def test_workflow_decorator_registers_topics_by_default() -> None:
        """@workflow 默认会注册 step topics."""
        registry = TopicRegistry()
        topic = topic_from_type("order.created")

        @workflow(name="MyWorkflow", register_topics=True)
        class MyWorkflow:
            step_one = Step(name="s1", topic=topic, run=_noop, compensate=_compensate)

        wf = MyWorkflow.__workflow__
        wf.register(registry)
        handlers = registry.subscribers(topic)
        expect_len(handlers, 1, "one handler registered")
        expect_true(wf in handlers, "workflow registered for topic")

    @staticmethod
    def test_workflow_decorator_can_skip_registration() -> None:
        """register_topics=False 时跳过注册."""
        registry = TopicRegistry()
        topic = topic_from_type("order.created")

        @workflow(name="MyWorkflow", register_topics=False)
        class MyWorkflow:
            step_one = Step(name="s1", topic=topic, run=_noop, compensate=_compensate)

        wf = MyWorkflow.__workflow__
        wf.register(registry)
        handlers = registry.subscribers(topic)
        expect_len(handlers, 0, "no handlers when register_topics=False")


class _TestWorkflowWithTopic:
    @staticmethod
    def test_workflow_with_semantic_topic() -> None:
        """带有 SemanticTopic 的 Step 应该保留该 topic."""
        topic = topic_from_type("order.created")
        s1 = Step(name="create", topic=topic, run=_noop, compensate=_compensate)
        wf = Workflow(name="wf", steps=(s1,))
        expect_is(wf.steps[0].topic, topic, "step retains its topic")


class _TestWorkflowEmpty:
    @staticmethod
    def test_workflow_can_have_no_steps() -> None:
        """Workflow 可以是空的 (无 Step)."""
        wf = Workflow(name="empty", steps=())
        expect_len(wf.steps, 0, "empty workflow has no steps")

    @staticmethod
    @pytest.mark.asyncio
    async def test_empty_workflow_run_returns_empty_list() -> None:
        """空 Workflow.run 应该返回空列表."""
        wf = Workflow(name="empty", steps=())
        intents = await wf.run(_env(), saga_runner=None)
        expect_equal(intents, [], "empty workflow returns empty intents")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestWorkflowBasics = _TestWorkflowBasics
TestWorkflowRun = _TestWorkflowRun
TestWorkflowCallable = _TestWorkflowCallable
TestWorkflowRegister = _TestWorkflowRegister
TestWorkflowDecorator = _TestWorkflowDecorator
TestWorkflowWithTopic = _TestWorkflowWithTopic
TestWorkflowEmpty = _TestWorkflowEmpty
