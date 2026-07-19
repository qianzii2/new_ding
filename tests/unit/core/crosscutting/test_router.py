"""Agentic Router hook 测试(PR-16)。"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceRef, SourceKind
from corepkg.crosscutting.router import IntentClassifier, RegexClassifier
from corepkg.contracts.semantic import IntentAction, SemanticTopic, topic_from_type


class TestProtocolConformance:
    def test_regex_classifier_satisfies_protocol(self) -> None:
        assert isinstance(RegexClassifier(), IntentClassifier)


class TestRegexClassifier:
    @pytest.mark.asyncio
    async def test_returns_topic_when_keyword_matches(self) -> None:
        c = RegexClassifier()
        env = Envelope(text="我的订单查询")
        topic, conf = await c.classify(env)
        assert topic is not None
        assert topic.action == IntentAction.ORDER_QUERY
        assert conf == 1.0

    @pytest.mark.asyncio
    async def test_returns_none_when_no_match(self) -> None:
        c = RegexClassifier()
        env = Envelope(text="今天天气不错")
        topic, conf = await c.classify(env)
        assert topic is None
        assert conf == 0.0

    @pytest.mark.asyncio
    async def test_urgent_keyword(self) -> None:
        c = RegexClassifier()
        env = Envelope(text="紧急!系统挂了")
        topic, conf = await c.classify(env)
        assert topic is not None
        assert topic.action == IntentAction.URGENT
        assert conf == 1.0

    @pytest.mark.asyncio
    async def test_custom_keywords_override(self) -> None:
        c = RegexClassifier(
            keywords={
                IntentAction.ORDER_QUERY: ("foo", "bar"),
            },
        )
        env = Envelope(text="帮我看看 foo 这个")
        topic, conf = await c.classify(env)
        assert topic is not None
        assert topic.action == IntentAction.ORDER_QUERY

    def test_threshold_default(self) -> None:
        c = RegexClassifier()
        assert c.threshold == 0.7

    def test_threshold_custom(self) -> None:
        c = RegexClassifier(threshold=0.5)
        assert c.threshold == 0.5


class TestLLMRouterStub:
    """PR-18:LLMRouterStub 已删除(无意义占位,业务方应直接实现 IntentClassifier)。

    保留这个空 test class 是为了明确告知历史行为已迁移。
    如果将来重新提供 LLM stub,放在这里。
    """
    def test_llm_stub_removed(self) -> None:
        from corepkg.crosscutting import router as r
        assert not hasattr(r, "LLMRouterStub"), (
            "LLMRouterStub 已被 PR-18 删除;"
            "如需接入 LLM 路由,直接实现 IntentClassifier 协议。"
        )


class TestAppIntegration:
    def test_app_use_router_hook_off_by_default(self) -> None:
        from app import App

        app = App()
        assert app.container.classifier is None

    def test_app_use_router_hook_on_installs_regex(self) -> None:
        from app import App

        app = App(use_router_hook=True, router_threshold=0.5)
        assert isinstance(app.container.classifier, RegexClassifier)
        assert app.container.classifier.threshold == 0.5

    @pytest.mark.asyncio
    async def test_classifier_hook_fills_env_topic_when_none(self) -> None:
        from app import App

        captured = {}

        from corepkg.contracts.rule import RegexRule
        from corepkg.runtime.handler import handler as _handler
        from corepkg.contracts.intent import SendText

        @_handler(rules=[RegexRule(r".*")], block=True)
        async def h(env, send):
            captured["topic"] = env.topic
            return [SendText("ok")]

        app = App(use_router_hook=True)
        app.register_handler(h)
        env = Envelope(text="订单状态查询")  # 无显式 topic,classifier 应补
        await app.dispatch(env)
        assert captured["topic"] is not None
        assert captured["topic"].action == IntentAction.ORDER_QUERY

    @pytest.mark.asyncio
    async def test_classifier_does_not_overwrite_existing_topic(self) -> None:
        from app import App

        captured = {}

        from corepkg.contracts.rule import RegexRule
        from corepkg.runtime.handler import handler as _handler
        from corepkg.contracts.intent import SendText

        @_handler(rules=[RegexRule(r".*")], block=True)
        async def h(env, send):
            captured["topic"] = env.topic
            return [SendText("ok")]

        app = App(use_router_hook=True)
        app.register_handler(h)
        existing = topic_from_type("swap")
        env = Envelope(text="订单查询", topic=existing)
        await app.dispatch(env)
        assert captured["topic"] is existing  # 已被 env.topic 显式设,不被覆盖

    @pytest.mark.asyncio
    async def test_classifier_below_threshold_falls_back(self) -> None:
        from app import App
        from corepkg.crosscutting.router import IntentClassifier

        captured = {}

        class StrictClassifier:
            threshold = 0.95

            async def classify(self, env):
                # 故意返回 conf=0.5(低于 0.95)
                return topic_from_type("order.query"), 0.5

        from corepkg.contracts.rule import RegexRule
        from corepkg.runtime.handler import handler as _handler
        from corepkg.contracts.intent import SendText

        @_handler(rules=[RegexRule(r".*")], block=True)
        async def h(env, send):
            captured["topic"] = env.topic
            return [SendText("ok")]

        app = App(use_router_hook=True)
        app.container.classifier = StrictClassifier()
        app.register_handler(h)
        env = Envelope(text="订单查询")  # env.topic 为 None
        await app.dispatch(env)
        # conf=0.5 < threshold=0.95,不应注入 topic
        assert captured["topic"] is None