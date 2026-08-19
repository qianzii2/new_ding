# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""集成测试: 完整 dispatch 管道、YAML 加载、Handler 注册与调度.

测试场景:
- 正常: Handler 注册→dispatch→Intent 收集
- 边界: hop_limit 截断、空 handlers、无匹配 handler
- 错误: handler 异常隔离、缺少依赖
- 状态: Intent 收集结果验证
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import Intent, send_text
from corepkg.contracts.rule import KeywordRule, RegexRule, SourceRule
from corepkg.runtime.handler import handler, HandlerSpec, spec_from, call_handler
from corepkg.runtime.matching import HandlerGroup, HOP_LIMIT
from corepkg.runtime.sender import Sender


# =============================================================================
# 测试用的 Handler 定义
# =============================================================================


@handler(
    name="test_echo",
    rules=[KeywordRule("hello")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=10,
    allow_echo=True,
)
async def _echo_handler(env: Envelope, send: Sender) -> list[Intent]:
    return [send_text(f"echo: {env.text}")]


@handler(
    name="test_order",
    rules=[RegexRule(r"^/订单\s+(\S+)\s*$")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=20,
    allow_echo=True,
)
async def _order_handler(env: Envelope, send: Sender) -> list[Intent]:
    if env.match is None:
        return [send_text("查询失败")]
    order_id = env.match.group(1)
    return [send_text(f"订单 {order_id} 状态: 已发货")]


@handler(
    name="test_blocking",
    rules=[KeywordRule("block")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=5,
    block=True,
)
async def _blocking_handler(env: Envelope, send: Sender) -> list[Intent]:
    return [send_text("blocked")]


@handler(
    name="test_non_blocking",
    rules=[KeywordRule("block")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=10,
    block=False,
)
async def _non_blocking_handler(env: Envelope, send: Sender) -> list[Intent]:
    return [send_text("non-block")]


@handler(
    name="test_dingtalk_only",
    rules=[KeywordRule("hello")],
    sources=[SourceKind.DINGTALK],
    send_to=[Target(kind="bot", name="bot1")],
    priority=10,
)
async def _dingtalk_only_handler(env: Envelope, send: Sender) -> list[Intent]:
    return [send_text("dingtalk only")]


@handler(
    name="test_with_dep",
    rules=[KeywordRule("dep")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=10,
    deps=["my_service"],
)
async def _dep_handler(env: Envelope, send: Sender, *, my_service: str) -> list[Intent]:
    return [send_text(f"service: {my_service}")]


class TestHandlerRegistration:
    """Handler 注册与 Spec 提取."""

    @staticmethod
    def test_spec_from_decorated_handler() -> None:
        """从 @handler 装饰的函数提取 HandlerSpec."""
        spec = spec_from(_echo_handler)
        assert isinstance(spec, HandlerSpec)
        assert spec.name == "test_echo"
        assert len(spec.rules) == 1
        assert isinstance(spec.rules[0], KeywordRule)

    @staticmethod
    def test_spec_priority() -> None:
        """HandlerSpec 携带 priority."""
        spec = spec_from(_echo_handler)
        assert spec.priority == 10

    @staticmethod
    def test_spec_send_to() -> None:
        """HandlerSpec 携带 send_to 目标."""
        spec = spec_from(_echo_handler)
        assert len(spec.send_to) == 1
        assert spec.send_to[0].kind == "bot"
        assert spec.send_to[0].name == "bot1"

    @staticmethod
    def test_spec_block_default() -> None:
        """默认 block=True."""
        spec = spec_from(_echo_handler)
        assert spec.block is True

    @staticmethod
    def test_spec_non_blocking() -> None:
        """block=False 的 handler."""
        spec = spec_from(_non_blocking_handler)
        assert spec.block is False

    @staticmethod
    def test_spec_sources() -> None:
        """sources 过滤."""
        spec = spec_from(_dingtalk_only_handler)
        assert spec.sources is not None
        assert SourceKind.DINGTALK in spec.sources

    @staticmethod
    def test_spec_deps() -> None:
        """依赖注入."""
        spec = spec_from(_dep_handler)
        assert "my_service" in spec.deps

    @staticmethod
    def test_handler_without_decorator_raises() -> None:
        """未装饰的函数调用 spec_from 抛异常."""
        from corepkg.runtime.handler import HandlerNotRegisteredError

        async def _plain(env: Envelope, send: Sender) -> None:
            pass

        with pytest.raises(HandlerNotRegisteredError):
            spec_from(_plain)


class TestHandlerGroupDispatch:
    """HandlerGroup: 注册与 dispatch."""

    @staticmethod
    async def test_dispatch_matching_handler(peer_registry: Any) -> None:
        """匹配的 handler 被调用."""
        group = HandlerGroup()
        group.add(_echo_handler)
        env = Envelope(
            text="hello world",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={},
        )
        assert len(intents) >= 1, "应至少收集到一个 Intent"

    @staticmethod
    async def test_dispatch_no_match_returns_empty(peer_registry: Any) -> None:
        """无匹配 handler 返回空列表."""
        group = HandlerGroup()
        group.add(_echo_handler)
        env = Envelope(
            text="no match here",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={},
        )
        assert len(intents) == 0, "无匹配应返回空列表"

    @staticmethod
    async def test_blocking_handler_stops_chain(peer_registry: Any) -> None:
        """block=True 的 handler 阻止后续 handler."""
        group = HandlerGroup()
        group.add(_blocking_handler)  # priority=5, block=True
        group.add(_non_blocking_handler)  # priority=10, block=False
        env = Envelope(
            text="block me",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={},
        )
        # blocking handler 应该被调用, non-blocking 被跳过
        texts = [i.text for i in intents if hasattr(i, "text")]
        assert "blocked" in texts, "blocking handler 应被调用"
        assert "non-block" not in texts, "non-blocking handler 应被跳过"

    @staticmethod
    async def test_source_filtering(peer_registry: Any) -> None:
        """sources 过滤: 非 dingtalk 来源不触发 dingtalk_only handler."""
        group = HandlerGroup()
        group.add(_dingtalk_only_handler)
        # ERP 来源
        env = Envelope(
            text="hello",
            type="erp.message",
            source=SourceRef(kind=SourceKind.ERP, name="erp-sys"),
        )
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={},
        )
        assert len(intents) == 0, "ERP 来源不应触发 dingtalk_only handler"

    @staticmethod
    async def test_hop_limit_exceeded(peer_registry: Any) -> None:
        """hop_count 超限时丢弃消息."""
        group = HandlerGroup()
        group.add(_echo_handler)
        env = Envelope(
            text="hello",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            hop_count=100,
        )
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={}, hop_limit=5,
        )
        assert len(intents) == 0, "hop_count 超限应返回空列表"


class TestHandlerGroupDarkScenarios:
    """HandlerGroup 暗场景."""

    @staticmethod
    async def test_handler_exception_is_isolated(peer_registry: Any) -> None:
        """handler 异常不影响其他 handler."""
        @handler(
            name="crashing",
            rules=[KeywordRule("crash")],
            send_to=[Target(kind="bot", name="bot1")],
            priority=5,
            block=False,
        )
        async def _crash(env: Envelope, send: Sender) -> list[Intent]:
            msg = "intentional crash"
            raise RuntimeError(msg)

        @handler(
            name="survivor",
            rules=[KeywordRule("crash")],
            send_to=[Target(kind="bot", name="bot1")],
            priority=10,
            block=False,
        )
        async def _survivor(env: Envelope, send: Sender) -> list[Intent]:
            return [send_text("survived")]

        group = HandlerGroup()
        group.add(_crash)
        group.add(_survivor)
        env = Envelope(
            text="crash",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={},
        )
        texts = [i.text for i in intents if hasattr(i, "text")]
        assert "survived" in texts, "survivor handler 应执行"

    @staticmethod
    async def test_handler_with_missing_dep_raises(peer_registry: Any) -> None:
        """缺少依赖时 call_handler 抛出 HandlerDependencyError."""
        group = HandlerGroup()
        group.add(_dep_handler)
        env = Envelope(
            text="dep",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        from corepkg.runtime.handler import HandlerDependencyError
        # 这个 handler 需要 my_service 依赖, 但我们不提供
        with pytest.raises(HandlerDependencyError):
            await call_handler(
                _dep_handler,
                env=env,
                send=Sender(handler_targets=[], env=env),
                deps={},
                declared_deps=_dep_handler.__handler_spec__.deps,
            )

    @staticmethod
    async def test_empty_handler_group(peer_registry: Any) -> None:
        """空 HandlerGroup dispatch 返回空列表."""
        group = HandlerGroup()
        env = Envelope(text="hello", type="test")
        intents = await group.collect_intents(
            env, peers=peer_registry, deps={},
        )
        assert len(intents) == 0


class TestHandlerSignature:
    """Handler 签名校验."""

    @staticmethod
    def test_valid_signature() -> None:
        """合法的 handler 签名."""
        @handler(
            name="valid",
            rules=[KeywordRule("x")],
            send_to=[Target(kind="bot", name="bot1")],
        )
        async def _valid(env: Envelope, send: Sender) -> list[Intent]:
            return []

        spec = spec_from(_valid)
        assert spec.name == "valid"

    @staticmethod
    def test_class_based_handler() -> None:
        """类形式的 handler."""
        @handler(
            name="class_based",
            rules=[KeywordRule("x")],
            send_to=[Target(kind="bot", name="bot1")],
        )
        class _ClassHandler:
            async def handle(self, env: Envelope, send: Sender) -> list[Intent]:
                return []

        spec = spec_from(_ClassHandler)
        assert spec.name == "class_based"

    @staticmethod
    def test_empty_rules_raises() -> None:
        """空规则列表抛出 HandlerConfigError."""
        from corepkg.runtime.handler import HandlerConfigError
        with pytest.raises(HandlerConfigError, match="规则不能为空"):
            @handler(name="bad", rules=[])
            async def _bad(env: Envelope, send: Sender) -> None:
                pass

    @staticmethod
    def test_invalid_signature_raises() -> None:
        """缺少 env/send 参数抛异常."""
        from corepkg.runtime.handler import HandlerSignatureError

        with pytest.raises(HandlerSignatureError):
            @handler(name="bad", rules=[KeywordRule("x")])
            async def _bad() -> None:
                pass

    @staticmethod
    def test_deps_in_signature() -> None:
        """依赖通过 kw-only 参数注入."""
        @handler(
            name="with_deps",
            rules=[KeywordRule("x")],
            send_to=[Target(kind="bot", name="bot1")],
        )
        async def _with_deps(env: Envelope, send: Sender, *, db: str) -> list[Intent]:
            return []

        spec = spec_from(_with_deps)
        assert "db" in spec.deps