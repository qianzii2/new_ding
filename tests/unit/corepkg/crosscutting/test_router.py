# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Agentic Router hook 测试."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app import App
from corepkg.contracts.envelope import Envelope, SemanticMeta
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import RegexRule
from corepkg.contracts.semantic import SemanticTopic, topic_from_type
from corepkg.crosscutting import router as router_module
from corepkg.crosscutting.router import IntentClassifier, RegexClassifier
from corepkg.runtime.handler import handler
from features.semantic import BUSINESS_CLASSIFIER_KEYWORDS, ORDER_QUERY, URGENT
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_is,
    expect_none,
    expect_not_none,
    expect_true,
)


class _TestProtocolConformance:
    @staticmethod
    def test_regex_classifier_satisfies_protocol() -> None:
        expect_true(
            isinstance(RegexClassifier(), IntentClassifier),
            "isinstance(RegexClassifier(), IntentClassifier)",
        )


class _TestRegexClassifier:
    @pytest.mark.asyncio
    @staticmethod
    async def test_returns_topic_when_keyword_matches() -> None:
        c = RegexClassifier(keywords=BUSINESS_CLASSIFIER_KEYWORDS)
        env = Envelope(text="我的订单查询")
        topic, conf = await c.classify(env)
        expect_not_none(topic, "分类器应返回语义主题")
        expect_equal(
            topic.action, ORDER_QUERY, "topic.action == ORDER_QUERY"
        )
        expect_equal(conf, 1.0, "conf == 1.0")

    @pytest.mark.asyncio
    @staticmethod
    async def test_returns_none_when_no_match() -> None:
        c = RegexClassifier()
        env = Envelope(text="今天天气不错")
        topic, conf = await c.classify(env)
        expect_none(topic, "topic is None")
        expect_equal(conf, 0.0, "conf == 0.0")

    @pytest.mark.asyncio
    @staticmethod
    async def test_urgent_keyword() -> None:
        c = RegexClassifier(keywords=BUSINESS_CLASSIFIER_KEYWORDS)
        env = Envelope(text="紧急!系统挂了")
        topic, conf = await c.classify(env)
        expect_not_none(topic, "分类器应返回语义主题")
        expect_equal(topic.action, URGENT, "topic.action == URGENT")
        expect_equal(conf, 1.0, "conf == 1.0")

    @pytest.mark.asyncio
    @staticmethod
    async def test_custom_keywords_override() -> None:
        c = RegexClassifier(
            keywords={
                ORDER_QUERY: ("foo", "bar"),
            },
        )
        env = Envelope(text="帮我看看 foo 这个")
        topic, _conf = await c.classify(env)
        expect_not_none(topic, "分类器应返回语义主题")
        expect_equal(
            topic.action, ORDER_QUERY, "topic.action == ORDER_QUERY"
        )

    @staticmethod
    def test_threshold_default() -> None:
        c = RegexClassifier()
        expect_equal(c.threshold, 0.7, "c.threshold == 0.7")

    @staticmethod
    def test_threshold_custom() -> None:
        c = RegexClassifier(threshold=0.5)
        expect_equal(c.threshold, 0.5, "c.threshold == 0.5")


class _TestLLMRouterStub:
    """PR-18:LLMRouterStub 已删除,业务方应直接实现 IntentClassifier.

    保留这个空测试类是为了明确告知历史行为已迁移。
    如果将来重新提供 LLM stub,则放在这里。
    """

    @staticmethod
    def test_llm_stub_removed() -> None:
        expect_false(
            hasattr(router_module, "LLMRouterStub"),
            "LLMRouterStub 已被 PR-18 删除;如需接入 LLM 路由,直接实现 IntentClassifier 协议。",
        )


class _TestAppIntegration:
    @staticmethod
    def test_app_use_router_hook_off_by_default() -> None:
        app = App()
        expect_none(app.container.classifier, "app.container.classifier is None")

    @staticmethod
    def test_app_use_router_hook_on_installs_regex() -> None:
        app = App(use_router_hook=True, router_threshold=0.5)
        expect_true(
            isinstance(app.container.classifier, RegexClassifier),
            "isinstance(app.container.classifier, RegexClassifier)",
        )
        expect_equal(
            app.container.classifier.threshold, 0.5, "app.container.classifier.threshold == 0.5"
        )

    @pytest.mark.asyncio
    @staticmethod
    async def test_classifier_hook_fills_env_topic_when_none() -> None:
        captured: dict[str, SemanticTopic | None] = {}

        @handler(rules=[RegexRule(r".*")], block=True)
        async def h(env: Envelope, send: Any) -> list[send_text]:
            await asyncio.sleep(0)
            del send
            captured["topic"] = env.topic
            return [send_text("ok")]

        app = App(use_router_hook=True)
        app.register_handler(h)
        env = Envelope(text="订单状态查询")  # 无显式 topic,classifier 应补
        await app.start()
        await app.dispatch(env)
        await app.stop()
        expect_not_none(captured["topic"], "分类器钩子应补充语义主题")
        expect_equal(
            captured["topic"].action,
            ORDER_QUERY,
            'captured["topic"].action == ORDER_QUERY',
        )

    @pytest.mark.asyncio
    @staticmethod
    async def test_classifier_does_not_overwrite_existing_topic() -> None:
        captured: dict[str, SemanticTopic | None] = {}

        @handler(rules=[RegexRule(r".*")], block=True)
        async def h(env: Envelope, send: Any) -> list[send_text]:
            await asyncio.sleep(0)
            del send
            captured["topic"] = env.topic
            return [send_text("ok")]

        app = App(use_router_hook=True)
        app.register_handler(h)
        existing = topic_from_type("swap")
        env = Envelope(text="订单查询", meta=SemanticMeta(topic=existing))
        await app.start()
        await app.dispatch(env)
        await app.stop()
        expect_is(captured["topic"], existing, "显式语义主题不应被分类器覆盖")

    @pytest.mark.asyncio
    @staticmethod
    async def test_classifier_below_threshold_falls_back() -> None:
        captured: dict[str, SemanticTopic | None] = {}

        class StrictClassifier:
            threshold = 0.95

            @staticmethod
            async def classify(env: Envelope) -> tuple[SemanticTopic | None, float]:
                del env
                # 故意返回低于阈值的置信度。
                return topic_from_type("order.query"), 0.5

        @handler(rules=[RegexRule(r".*")], block=True)
        async def h(env: Envelope, send: Any) -> list[send_text]:
            await asyncio.sleep(0)
            del send
            captured["topic"] = env.topic
            return [send_text("ok")]

        app = App(use_router_hook=True)
        app.container.classifier = StrictClassifier()
        app.register_handler(h)
        env = Envelope(text="订单查询")  # env.topic 为 None
        await app.start()
        await app.dispatch(env)
        await app.stop()
        # conf=0.5 < threshold=0.95,不应注入 topic
        expect_none(captured["topic"], 'captured["topic"] is None')


TestAppIntegration = _TestAppIntegration
TestLLMRouterStub = _TestLLMRouterStub
TestProtocolConformance = _TestProtocolConformance
TestRegexClassifier = _TestRegexClassifier
