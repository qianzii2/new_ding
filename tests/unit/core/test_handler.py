"""handler + Sender + Matching 测试。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

# BotInstance 依赖真实钉钉 SDK;未装时整个模块 skip。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.runtime.handler import call_handler, handler, spec_from
from corepkg.runtime.logging import get_logger
from corepkg.runtime.matching import HOP_LIMIT, HandlerGroup
from corepkg.runtime.peer import BotInstance, PeerRegistry
from corepkg.contracts.rule import AllRule, KeywordRule, RegexRule
from corepkg.runtime.sender import NotSupportedForErpError, Sender, SendResult

logger = get_logger(__name__)


def _env(text: str = "", type_: str = "t",
         source_kind: SourceKind = SourceKind.DINGTALK,
         source_name: str = "bot") -> Envelope:
    return Envelope(
        type=type_, text=text, msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=source_kind, name=source_name),
    )


def _bot(name: str = "default") -> BotInstance:
    return BotInstance(
        name=name, app_key="k", app_secret="s", robot_code="r",
        conversation_windows={"default": "open_id"},
        webhooks={"default": "https://example.com/hook"},
    )


# ---------------------------------------------------------------------------
# handler 装饰器
# ---------------------------------------------------------------------------

class TestHandlerDecorator:
    def test_function_form(self) -> None:
        @handler(rules=[KeywordRule("hi")], deps=["x"])
        async def fn(env, send, *, x):
            return x
        spec = spec_from(fn)
        assert spec.deps == ("x",)
        assert spec.rules and isinstance(spec.rules[0], KeywordRule)

    def test_class_form(self) -> None:
        @handler(rules=[KeywordRule("hi")], deps=["x"])
        class H:
            async def handle(self, env, send, *, x):
                return x
        spec = spec_from(H)
        assert spec.deps == ("x",)
        assert spec.priority == 100
        assert spec.block is True
        assert spec.allow_echo is False

    def test_infer_name(self) -> None:
        @handler(rules=[KeywordRule("hi")])
        class MyCmdHandler:
            async def handle(self, env, send):
                pass
        assert spec_from(MyCmdHandler).name == "mycmdhandler"

    def test_explicit_name(self) -> None:
        @handler(rules=[KeywordRule("hi")], name="my-plugin")
        async def fn(env, send):
            pass
        assert spec_from(fn).name == "my-plugin"

    def test_empty_rules_raises(self) -> None:
        with pytest.raises(ValueError):
            handler(rules=[])

    def test_missing_dep_kwonly_raises(self) -> None:
        with pytest.raises(TypeError) as exc_info:
            @handler(rules=[KeywordRule("hi")], deps=["missing_dep"])
            async def fn(env, send):
                pass
        assert "missing_dep" in str(exc_info.value)

    def test_no_env_or_send_raises(self) -> None:
        with pytest.raises(TypeError):
            @handler(rules=[KeywordRule("hi")])
            async def fn(env):  # 缺 send
                pass


class TestCallHandler:
    async def test_kwonly_injection(self) -> None:
        captured: dict[str, Any] = {}

        @handler(rules=[KeywordRule("hi")], deps=["a", "b"])
        async def fn(env, send, *, a, b):
            captured["a"] = a
            captured["b"] = b

        env = _env(text="hi")
        send = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        await call_handler(spec_from(fn).fn, env=env, send=send,
                           deps={"a": 1, "b": 2}, declared_deps=spec_from(fn).deps)
        assert captured == {"a": 1, "b": 2}

    async def test_missing_dep_raises(self) -> None:
        @handler(rules=[KeywordRule("hi")], deps=["x"])
        async def fn(env, send, *, x):
            pass

        env = _env(text="hi")
        send = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        with pytest.raises(KeyError):
            await call_handler(spec_from(fn).fn, env=env, send=send,
                               deps={}, declared_deps=spec_from(fn).deps)


# ---------------------------------------------------------------------------
# Sender
# ---------------------------------------------------------------------------

class TestSenderTargets:
    def test_basic_targets(self) -> None:
        env = _env()
        targets = [Target(kind="bot", name="default", window="default")]
        s = Sender(handler_targets=targets, env=env, peers=PeerRegistry())
        assert s.targets == tuple(targets)

    def test_dedup_handler_and_reply(self) -> None:
        env = _env()
        env2 = Envelope(
            type=env.type, source=env.source, msg_kind=env.msg_kind,
            text=env.text, reply_to=Target(kind="bot", name="default"),
        )
        targets = [Target(kind="bot", name="default", window="default")]
        s = Sender(handler_targets=targets, env=env2, peers=PeerRegistry())
        # kind+name 相同去重,只保留 handler_targets 中的
        assert len(s.targets) == 1
        assert s.targets[0].window == "default"

    def test_echo_filtered_when_not_allowed(self) -> None:
        # source.name 与 target.name 一致 → 跳过
        env = _env(source_name="default")
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=PeerRegistry())
        assert s.targets == ()

    def test_echo_allowed(self) -> None:
        env = _env(source_name="default")
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=PeerRegistry(), allow_echo=True)
        assert len(s.targets) == 1

    def test_no_targets_returns_empty(self) -> None:
        env = _env()
        s = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        assert s.targets == ()


class TestSenderDispatch:
    async def test_text_records_intent(self) -> None:
        """阶段3:Sender.text() 现在记录 Intent 到 _recorded_intents。"""
        from corepkg.runtime.sender import apply_intents

        env = _env(source_name="erp_main")  # 避免 echo
        bot = _bot("default")
        peers = PeerRegistry({"default": bot})
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        called: list[str] = []
        async def fake_send(content, **kwargs):
            called.append(content)
            return True
        bot.send_text = fake_send  # type: ignore[assignment]
        # text() 现在只记录 Intent,不实际发送
        result = await s.text("hello")
        assert result.succeeded == 0
        assert len(s.intents()) == 1
        # apply_intents 实际发送
        result = await apply_intents(s.intents(), peers=peers)
        assert result.succeeded == 1
        assert called == ["hello"]

    async def test_window_propagated_to_bot_peer(self) -> None:
        """P0-1 验证:apply_intents 必须把 Target.window 透传到 BotInstance.send_text。"""
        from corepkg.runtime.sender import apply_intents

        env = _env(source_name="other")
        bot = _bot("default")
        peers = PeerRegistry({"default": bot})
        targets = [Target(kind="bot", name="default", window="ops")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        captured: dict[str, Any] = {}

        async def fake_send(content, **kwargs):
            captured["window"] = kwargs.get("window")
            return True

        bot.send_text = fake_send  # type: ignore[assignment]
        await s.text("hi")
        await apply_intents(s.intents(), peers=peers)
        assert captured["window"] == "ops"

    async def test_message_type_propagated_to_erp_peer(self) -> None:
        """P0-2 验证:apply_intents 必须把 Target.message_type 透传到 ErpInstance。"""
        from corepkg.runtime.sender import apply_intents
        from corepkg.runtime.peer import ErpInstance
        env = _env(source_name="other")
        erp = ErpInstance(name="erp_a", ws_url="ws://x/")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a", message_type="erp.order_reply")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        captured: dict[str, Any] = {}

        async def fake_send(content, **kwargs):
            captured["message_type"] = kwargs.get("message_type")
            return True

        erp.send_text = fake_send  # type: ignore[assignment]
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        assert result.succeeded == 1
        assert captured["message_type"] == "erp.order_reply"

    async def test_failure_captured(self) -> None:
        from corepkg.runtime.sender import apply_intents

        env = _env(source_name="erp_main")
        bot = _bot("default")
        peers = PeerRegistry({"default": bot})
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        async def fake_send(content, **kwargs):
            return False
        bot.send_text = fake_send  # type: ignore[assignment]
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        assert result.failed == 1
        assert "default" in result.errors

    async def test_erp_target_with_at_raises(self) -> None:
        env = _env(source_name="somewhere")
        from corepkg.runtime.peer import ErpInstance
        erp = ErpInstance(name="erp_a", ws_url="ws://x/")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        with pytest.raises(NotSupportedForErpError):
            await s.text("hi", at=["13800000000"])

    async def test_erp_target_with_is_at_all_raises(self) -> None:
        env = _env(source_name="somewhere")
        from corepkg.runtime.peer import ErpInstance
        erp = ErpInstance(name="erp_a", ws_url="ws://x/")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        with pytest.raises(NotSupportedForErpError):
            await s.text("hi", is_at_all=True)

    async def test_erp_target_without_at_ok(self) -> None:
        from corepkg.runtime.sender import apply_intents
        from corepkg.runtime.peer import ErpInstance
        env = _env(source_name="somewhere")
        erp = ErpInstance(name="erp_a", ws_url="ws://x/")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        # 没连 ws,send_text 会返回 False,但不应抛
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        assert result.failed == 1  # 没连接

    async def test_multi_target_concurrent(self) -> None:
        from corepkg.runtime.sender import apply_intents
        env = _env(source_name="somewhere")
        b1, b2 = _bot("a"), _bot("b")
        peers = PeerRegistry({"a": b1, "b": b2})
        targets = [Target(kind="bot", name="a"), Target(kind="bot", name="b")]
        s = Sender(handler_targets=targets, env=env, peers=peers)

        async def ok(content, **kwargs):
            return True

        b1.send_text = ok  # type: ignore[assignment]
        b2.send_text = ok  # type: ignore[assignment]
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        assert result.succeeded == 2

    async def test_reply_to_auto_added(self) -> None:
        from corepkg.runtime.sender import apply_intents
        env = _env(source_name="somewhere")
        env = Envelope(
            type=env.type, source=env.source, msg_kind=env.msg_kind,
            text=env.text,
            reply_to=Target(kind="bot", name="admin"),
        )
        bot = _bot("admin")
        peers = PeerRegistry({"admin": bot})
        s = Sender(handler_targets=(), env=env, peers=peers)
        async def ok(content, **kwargs):
            return True
        bot.send_text = ok  # type: ignore[assignment]
        await s.text("hello")
        result = await apply_intents(s.intents(), peers=peers)
        assert result.succeeded == 1
        assert s.targets == (Target(kind="bot", name="admin"),)


# ---------------------------------------------------------------------------
# Matching 调度
# ---------------------------------------------------------------------------

class TestHandlerGroup:
    def _build(self, *objs: Any) -> tuple[HandlerGroup, dict[str, Any], PeerRegistry]:
        deps: dict[str, Any] = {}
        group = HandlerGroup()
        for o in objs:
            group.add(o)
        peers = PeerRegistry()
        return group, deps, peers

    async def test_priority_order(self) -> None:
        order: list[str] = []

        @handler(rules=[KeywordRule("ping")], name="hi", priority=10, block=True)
        async def hi(env, send):
            order.append("hi")
        @handler(rules=[KeywordRule("ping")], name="lo", priority=50, block=True)
        async def lo(env, send):
            order.append("lo")

        group, deps, peers = self._build(hi, lo)
        env = _env(text="ping")
        outcomes = await group.dispatch(env, peers=peers, deps=deps)
        assert order == ["hi"]  # block,hi 先命中就停
        assert len(outcomes) == 1

    async def test_block_false_runs_all(self) -> None:
        order: list[str] = []

        @handler(rules=[KeywordRule("ping")], name="a", priority=10, block=False)
        async def a(env, send):
            order.append("a")
        @handler(rules=[KeywordRule("ping")], name="b", priority=20, block=False)
        async def b(env, send):
            order.append("b")

        group, deps, peers = self._build(a, b)
        env = _env(text="ping")
        outcomes = await group.dispatch(env, peers=peers, deps=deps)
        assert set(order) == {"a", "b"}
        assert len(outcomes) == 2

    async def test_sources_filter(self) -> None:
        called = []

        @handler(rules=[KeywordRule("hi")], sources=[SourceKind.ERP], name="only_erp")
        async def fn(env, send):
            called.append("erp")

        @handler(rules=[KeywordRule("hi")], sources=[SourceKind.DINGTALK], name="only_dt")
        async def fn2(env, send):
            called.append("dt")

        group = HandlerGroup()
        group.add(fn)
        group.add(fn2)
        peers = PeerRegistry()

        env = _env(text="hi", source_kind=SourceKind.DINGTALK)
        await group.dispatch(env, peers=peers, deps={})
        assert called == ["dt"]

    async def test_source_names_filter(self) -> None:
        called = []

        @handler(rules=[KeywordRule("hi")], source_names=["bot_a"], name="a_only")
        async def fn(env, send):
            called.append("a")

        group = HandlerGroup()
        group.add(fn)
        peers = PeerRegistry()

        env = _env(text="hi", source_name="bot_b")
        outcomes = await group.dispatch(env, peers=peers, deps={})
        assert called == []
        assert outcomes == []

    async def test_no_match_returns_empty(self) -> None:
        @handler(rules=[KeywordRule("hi")])
        async def fn(env, send):
            pass
        group = HandlerGroup()
        group.add(fn)
        outcomes = await group.dispatch(_env(text="bye"), peers=PeerRegistry(), deps={})
        assert outcomes == []

    async def test_handler_error_captured(self) -> None:
        @handler(rules=[KeywordRule("hi")])
        async def fn(env, send):
            raise RuntimeError("boom")
        group = HandlerGroup()
        group.add(fn)
        outcomes = await group.dispatch(_env(text="hi"), peers=PeerRegistry(), deps={})
        assert len(outcomes) == 1
        assert outcomes[0].error is not None
        assert isinstance(outcomes[0].error, RuntimeError)

    async def test_deps_injected(self) -> None:
        seen: list[int] = []

        @handler(rules=[KeywordRule("hi")], deps=["usecase"])
        async def fn(env, send, *, usecase):
            seen.append(usecase.value)

        class UC:
            value = 42

        group = HandlerGroup()
        group.add(fn)
        await group.dispatch(_env(text="hi"), peers=PeerRegistry(), deps={"usecase": UC()})
        assert seen == [42]

    async def test_hop_limit(self) -> None:
        @handler(rules=[KeywordRule("hi")])
        async def fn(env, send):
            pass
        group = HandlerGroup()
        group.add(fn)
        env = _env(text="hi").with_hop(HOP_LIMIT)
        outcomes = await group.dispatch(env, peers=PeerRegistry(), deps={})
        assert len(outcomes) == 1
        assert outcomes[0].handler_name == "__hop_limit__"

    async def test_hop_count_incremented_for_handler(self) -> None:
        """P0-3 验证:HandlerGroup._invoke 必须在调 handler 前 with_hop(+1)。"""
        captured: list[Envelope] = []

        @handler(rules=[KeywordRule("hi")])
        async def fn(env, send):
            captured.append(env)

        group = HandlerGroup()
        group.add(fn)
        env = _env(text="hi")  # hop_count=0
        await group.dispatch(env, peers=PeerRegistry(), deps={})
        assert len(captured) == 1
        # 入 handler 时 hop_count 应已 +1
        assert captured[0].hop_count == 1

    async def test_hop_increment_chain(self) -> None:
        """多 handler 链路每次都 +1。"""
        captured_hops: list[int] = []

        @handler(rules=[KeywordRule("hi")], block=False)
        async def a(env, send):
            captured_hops.append(env.hop_count)

        @handler(rules=[KeywordRule("hi")], block=False)
        async def b(env, send):
            captured_hops.append(env.hop_count)

        group = HandlerGroup()
        group.add(a)
        group.add(b)
        await group.dispatch(_env(text="hi"), peers=PeerRegistry(), deps={})
        assert sorted(captured_hops) == [1, 1]

    async def test_rule_match_passed_to_env(self) -> None:
        captured_match = []

        @handler(rules=[RegexRule(r"^/cmd\s+(\S+)")], name="cmd")
        async def fn(env, send):
            captured_match.append(env.match)

        group = HandlerGroup()
        group.add(fn)
        await group.dispatch(_env(text="/cmd hello"), peers=PeerRegistry(), deps={})
        assert len(captured_match) == 1
        assert captured_match[0] is not None
        assert captured_match[0].group(1) == "hello"