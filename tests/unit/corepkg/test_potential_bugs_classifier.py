# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""RegexClassifier + Intent 工厂 + 边界契约测试.

观察到的潜在 bug:

1. ``RegexClassifier.classify`` 在 ``env.text = ""`` 时, 循环空字符串
   永远不命中, 返回 ``(None, 0.0)``. 这是预期. 但若 ``env.text`` 是 None
   (Type hint 说 str, 但 msgspec Struct 实际可能接受 None), 触发
   ``AttributeError: 'NoneType' object has no attribute 'lower'`` —
   ``(env.text or "").lower()`` 中 ``None or ""`` 返回 "" — 实际是安全的.
   但 ``env.text.lower()`` 不存在则需 if 守卫 (已用 ``or`` 守住).

2. ``audit_log(action="x")`` 把 action 装到 payload, 后续
   ``AuditLogRaised.action=intent.payload.get("action", "")`` 读回 —
   双向契约应锁定.

3. ``remember(key="x", value=y)`` 构造的 Intent, payload 结构契约.

4. ``raise_command(cmd)`` 构造 RaiseCommandIntent, payload["command"] = cmd.

5. ``send_text("")`` 空消息: 当前实现不拦截, 会产生空消息 Intent.
   期望: 是否拦截? 这是设计选择, 测试应锁定为契约 (不拦截).

Tests:
- :class:`TestRegexClassifierEdgeCases` — 各种 text 输入
- :class:`TestAuditLogIntentFactory` — payload["action"] 契约
- :class:`TestRememberIntentFactory` — payload 结构
- :class:`TestRaiseCommandIntentFactory` — payload["command"]
- :class:`TestSendTextFactory` — 字段契约 + 空字符串
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, Target
from corepkg.contracts.intent import (
    AuditLogIntent,
    RaiseCommandIntent,
    RememberIntent,
    SendTextIntent,
    audit_log,
    raise_command,
    remember,
    send_text,
)
from corepkg.contracts.semantic import SemanticTopic
from corepkg.crosscutting.router import RegexClassifier
from features.semantic import BUSINESS_CLASSIFIER_KEYWORDS
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_isinstance,
    expect_none,
    expect_true,
)


# ---------------------------------------------------------------------------
# RegexClassifier
# ---------------------------------------------------------------------------


def _env(text: str) -> Envelope:
    return Envelope(type="x", text=text, msg_kind=MsgKind.TEXT)


class TestRegexClassifierEdgeCases:
    """RegexClassifier 在 text 为空 / None / 命中 / 不命中时行为."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_empty_text_returns_none() -> None:
        cls = RegexClassifier()
        topic, conf = await cls.classify(_env(""))
        expect_none(topic, "空 text 应返回 topic=None")
        expect_equal(conf, 0.0, "空 text 置信度应 = 0.0")

    @staticmethod
    @pytest.mark.asyncio
    async def test_text_matches_order_keyword() -> None:
        cls = RegexClassifier(keywords=BUSINESS_CLASSIFIER_KEYWORDS)
        topic, conf = await cls.classify(_env("查一下订单"))
        expect_isinstance(topic, SemanticTopic, "命中应返回 SemanticTopic")
        assert topic is not None  # mypy
        expect_equal(
            topic.action,
            "order.query",
            f"'订单' 关键字应 -> order.query, got {topic.action}",
        )
        expect_equal(conf, 1.0, "命中应置信度 = 1.0")

    @staticmethod
    @pytest.mark.asyncio
    async def test_text_unmatched_returns_none() -> None:
        cls = RegexClassifier()
        topic, conf = await cls.classify(_env("一段完全无关的随机文字 xyz"))
        expect_none(topic, "未命中应返回 None")
        expect_equal(conf, 0.0, "未命中应置信度 = 0.0")

    @staticmethod
    @pytest.mark.asyncio
    async def test_classifier_case_insensitive() -> None:
        """keyword 'order' 应大小写不敏感命中."""
        cls = RegexClassifier(keywords=BUSINESS_CLASSIFIER_KEYWORDS)
        topic, _ = await cls.classify(_env("please ORDER now"))
        expect_isinstance(topic, SemanticTopic, "ORDER 大写应命中 'order' keyword")
        assert topic is not None
        expect_equal(topic.action, "order.query")

    @staticmethod
    @pytest.mark.asyncio
    async def test_custom_keywords() -> None:
        """自定义 keywords 应覆盖默认."""
        cls = RegexClassifier(keywords={"custom.action": ("needle",)})
        topic, _ = await cls.classify(_env("this contains a needle here"))
        expect_isinstance(topic, SemanticTopic)
        assert topic is not None
        expect_equal(topic.action, "custom.action", "自定义 keyword 应生效")


# ---------------------------------------------------------------------------
# audit_log 工厂
# ---------------------------------------------------------------------------


class TestAuditLogIntentFactory:
    """audit_log(action, **fields) 工厂函数契约."""

    @staticmethod
    def test_action_stored_in_payload() -> None:
        intent = audit_log("order.created", order_id="123")
        expect_isinstance(intent, AuditLogIntent, "应返回 AuditLogIntent")
        expect_equal(
            intent.payload.get("action"),
            "order.created",
            "action 必须存到 payload",
        )
        expect_equal(
            intent.payload.get("order_id"),
            "123",
            "fields 应被合入 payload",
        )

    @staticmethod
    def test_action_empty_string_still_stored() -> None:
        intent = audit_log("")
        expect_equal(
            intent.payload.get("action"),
            "",
            "空 action 也应存储 (业务方可能 fill in)",
        )

    @staticmethod
    def test_trace_id_env_id_propagated() -> None:
        intent = audit_log("x", trace_id="t-1", env_id="e-1")
        expect_equal(intent.trace_id, "t-1", "trace_id 应传入")
        expect_equal(intent.env_id, "e-1", "env_id 应传入")


# ---------------------------------------------------------------------------
# remember 工厂
# ---------------------------------------------------------------------------


class TestRememberIntentFactory:
    """remember(key, value, **) 工厂函数契约."""

    @staticmethod
    def test_basic_key_value() -> None:
        intent = remember("user.last_seen", 12345)
        expect_isinstance(intent, RememberIntent, "应返回 RememberIntent")
        expect_equal(intent.payload.get("key"), "user.last_seen", "key 应在 payload")
        expect_equal(intent.payload.get("value"), 12345, "value 应在 payload")

    @staticmethod
    def test_ttl_optional() -> None:
        intent_no_ttl = remember("k", 1)
        intent_with_ttl = remember("k", 1, ttl=60)
        expect_true(
            "ttl" not in (intent_no_ttl.payload or {}),
            "未传 ttl 时 payload 不应含 ttl",
        )
        expect_equal(
            intent_with_ttl.payload.get("ttl"),
            60,
            "传 ttl=60 时 payload.ttl 应 = 60",
        )

    @staticmethod
    def test_value_can_be_any_type() -> None:
        for v in [42, "str", [1, 2], {"k": "v"}, None]:
            intent = remember("k", v)
            expect_equal(
                intent.payload.get("value"),
                v,
                f"value={v!r} 应原样存于 payload",
            )


# ---------------------------------------------------------------------------
# raise_command 工厂
# ---------------------------------------------------------------------------


class TestRaiseCommandIntentFactory:
    """raise_command(cmd) 工厂函数契约."""

    @staticmethod
    def test_command_stored_in_payload() -> None:
        cmd = {"type": "cancel", "order_id": "O-1"}
        intent = raise_command(cmd)
        expect_isinstance(intent, RaiseCommandIntent, "应返回 RaiseCommandIntent")
        expect_equal(
            intent.payload.get("command"),
            cmd,
            "cmd 应存在 payload['command']",
        )

    @staticmethod
    def test_raise_command_kind_field() -> None:
        intent = raise_command({"x": 1})
        expect_equal(
            intent.kind,
            "raise_command",
            "kind 字段应 = 'raise_command'",
        )


# ---------------------------------------------------------------------------
# send_text 工厂
# ---------------------------------------------------------------------------


class TestSendTextFactory:
    """send_text(text, **) 工厂函数契约."""

    @staticmethod
    def test_basic_text() -> None:
        intent = send_text("hello", target=Target(kind="bot", name="b1"))
        expect_isinstance(intent, SendTextIntent)
        expect_equal(intent.text, "hello", "text 应传入")
        expect_equal(intent.at, [], "at 默认 = []")
        # 注: msgspec field default_factory=list -> at = []
        # 但工厂函数签名是 at: list[str] | None = None
        # 实际 msgspec 看到 default=None 时不会调 factory, 见下个 test.

    @staticmethod
    def test_explicit_at_list() -> None:
        intent = send_text("hi", at=["u1", "u2"])
        expect_equal(intent.at, ["u1", "u2"], "at 应 = ['u1', 'u2']")

    @staticmethod
    def test_is_at_all() -> None:
        intent = send_text("hi", is_at_all=True)
        expect_true(intent.is_at_all, "is_at_all=True 应传入")

    @staticmethod
    def test_empty_text_creates_intent_anyway() -> None:
        """空 text 仍生成 Intent (是否拦截是 App 层职责).

        这是契约锁定: 工厂不拦截空 text. 若 App 应拦截, 在 dispatch 路径上做.
        """
        intent = send_text("", target=Target(kind="bot", name="b1"))
        expect_equal(intent.text, "", "空 text 仍生成 Intent")
        expect_equal(intent.kind, "send_text")


# pytest mark (asyncio_mode = auto 让 async def 自动跑)
