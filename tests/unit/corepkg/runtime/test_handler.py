# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""handler + Sender + Matching 测试。."""

from __future__ import annotations

import asyncio
from typing import Any, Never

import pytest

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.rule import KeywordRule, RegexRule
from corepkg.runtime.handler import call_handler, handler, spec_from
from corepkg.runtime.logging import get_logger
from corepkg.runtime.matching import HOP_LIMIT, HandlerGroup
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.sender import NotSupportedForErpError, Sender, apply_intents
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_in,
    expect_not_none,
    expect_true,
)

logger = get_logger(__name__)


def _env(
    text: str = "",
    type_: str = "t",
    source_kind: SourceKind = SourceKind.DINGTALK,
    source_name: str = "bot",
) -> Envelope:
    return Envelope(
        type=type_,
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=source_kind, name=source_name),
    )


class _FakePeer:
    def __init__(self, name: str, *, result: bool = True) -> None:
        self.name = name
        self.result = result

    async def send_text(self, _content: str, **_kwargs: Any) -> bool:
        return self.result

    async def send_image(self, _path_or_url: str, **_kwargs: Any) -> bool:
        return self.result

    async def send_file(self, _path: str, **_kwargs: Any) -> bool:
        return self.result

    async def stop(self) -> None:
        await asyncio.sleep(0)


def _bot(name: str = "default") -> _FakePeer:
    return _FakePeer(name)


# ---------------------------------------------------------------------------
# handler 装饰器
# ---------------------------------------------------------------------------


class _TestHandlerDecorator:
    @staticmethod
    def test_function_form() -> None:
        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any, *, x: Any) -> Any:
            return x

        spec = spec_from(fn)
        expect_equal(spec.deps, ("x",), 'spec.deps == ("x",)')
        expect_true(spec.rules, "spec.rules")
        expect_true(
            isinstance(spec.rules[0], KeywordRule), "isinstance(spec.rules[0], KeywordRule)"
        )

    @staticmethod
    def test_class_form() -> None:
        @handler(rules=[KeywordRule("hi")])
        class H:
            @staticmethod
            def handle(_env: Envelope, _send: Any, *, x: Any) -> Any:
                return x

        spec = spec_from(H)
        expect_equal(spec.deps, ("x",), 'spec.deps == ("x",)')
        expect_equal(spec.priority, 100, "spec.priority == 100")
        expect_true(spec.block, "默认应阻止后续 handler")
        expect_false(spec.allow_echo, "默认不应允许回显")

    @staticmethod
    def test_infer_name() -> None:
        @handler(rules=[KeywordRule("hi")])
        class MyCmdHandler:
            @staticmethod
            def handle(_env: Envelope, _send: Any) -> None:
                pass

        expect_equal(
            spec_from(MyCmdHandler).name,
            "mycmdhandler",
            'spec_from(MyCmdHandler).name == "mycmdhandler"',
        )

    @staticmethod
    def test_explicit_name() -> None:
        @handler(rules=[KeywordRule("hi")], name="my-plugin")
        def fn(_env: Envelope, _send: Any) -> None:
            pass

        expect_equal(spec_from(fn).name, "my-plugin", 'spec_from(fn).name == "my-plugin"')

    @staticmethod
    def test_empty_rules_raises() -> None:
        with pytest.raises(ValueError, match="规则"):
            handler(rules=[])

    @staticmethod
    def test_missing_dep_kwonly_raises() -> None:
        with pytest.raises(TypeError) as exc_info:

            @handler(rules=[KeywordRule("hi")], deps=["missing_dep"])
            def fn(_env: Envelope, _send: Any) -> None:
                pass

        expect_in("missing_dep", str(exc_info.value), '"missing_dep" in str(exc_info.value)')

    @staticmethod
    def test_no_env_or_send_raises() -> None:
        with pytest.raises(TypeError):

            @handler(rules=[KeywordRule("hi")])
            def fn(_env: Envelope) -> None:  # 缺 send
                pass


class _TestCallHandler:
    @staticmethod
    async def test_kwonly_injection() -> None:
        captured: dict[str, Any] = {}

        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any, *, a: Any, b: Any) -> None:
            captured["a"] = a
            captured["b"] = b

        env = _env(text="hi")
        send = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        await call_handler(
            spec_from(fn).fn,
            env=env,
            send=send,
            deps={"a": 1, "b": 2},
            declared_deps=spec_from(fn).deps,
        )
        expect_equal(captured, {"a": 1, "b": 2}, 'captured == {"a": 1, "b": 2}')

    @staticmethod
    async def test_missing_dep_raises() -> None:
        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any, *, x: Any) -> None:
            pass

        env = _env(text="hi")
        send = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        with pytest.raises(KeyError):
            await call_handler(
                spec_from(fn).fn, env=env, send=send, deps={}, declared_deps=spec_from(fn).deps
            )

    @staticmethod
    async def test_class_form_instance_method() -> None:
        """类形式(实例方法) handler 必须能被 call_handler 正确调用.

        历史 bug: _build_class_handler 生成的闭包第一个参数是 self, 但
        call_handler 用 fn(env, send) 调用, 导致 self=env / env=send 错位、
        send 缺失, 类形式 handler 真实 dispatch 时必抛 TypeError。本测试
        锚定该回归, 防止再次出现"只测 spec_from 元数据、不测调用路径"的失守.
        """

        @handler(rules=[KeywordRule("hi")])
        class H:
            def __init__(self) -> None:
                self.called = False

            async def handle(self, env: Envelope, send: Any, *, x: Any) -> str:
                self.called = True
                return f"{env.text}:{x}"

        env = _env(text="hi")
        send = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        spec = spec_from(H)
        result = await call_handler(
            spec.fn, env=env, send=send, deps={"x": 7}, declared_deps=spec.deps
        )
        expect_equal(result, "hi:7", '类形式实例方法 handler 返回值 == "hi:7"')

    @staticmethod
    async def test_class_form_staticmethod() -> None:
        """类形式(staticmethod) handler 必须能被 call_handler 正确调用."""

        @handler(rules=[KeywordRule("hi")])
        class H:
            @staticmethod
            async def handle(env: Envelope, send: Any) -> str:
                return f"static:{env.text}"

        env = _env(text="hi")
        send = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        spec = spec_from(H)
        result = await call_handler(spec.fn, env=env, send=send, deps={}, declared_deps=spec.deps)
        expect_equal(result, "static:hi", '类形式 staticmethod handler 返回值 == "static:hi"')


# ---------------------------------------------------------------------------
# Sender
# ---------------------------------------------------------------------------


class _TestSenderTargets:
    @staticmethod
    def test_basic_targets() -> None:
        env = _env()
        targets = [Target(kind="bot", name="default", window="default")]
        s = Sender(handler_targets=targets, env=env, peers=PeerRegistry())
        expect_equal(s.targets, tuple(targets), "s.targets == tuple(targets)")

    @staticmethod
    def test_dedup_handler_and_reply() -> None:
        env = _env()
        env2 = Envelope(
            type=env.type,
            source=env.source,
            msg_kind=env.msg_kind,
            text=env.text,
            reply_to=Target(kind="bot", name="default"),
        )
        targets = [Target(kind="bot", name="default", window="default")]
        s = Sender(handler_targets=targets, env=env2, peers=PeerRegistry())
        # kind+name 相同去重,只保留 handler_targets 中的
        expect_equal(len(s.targets), 1, "len(s.targets) == 1")
        expect_equal(s.targets[0].window, "default", 's.targets[0].window == "default"')

    @staticmethod
    def test_echo_filtered_when_not_allowed() -> None:
        # source.name 与 target.name 一致 → 跳过
        env = _env(source_name="default")
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=PeerRegistry())
        expect_equal(s.targets, (), "s.targets == ()")

    @staticmethod
    def test_echo_allowed() -> None:
        env = _env(source_name="default")
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=PeerRegistry(), allow_echo=True)
        expect_equal(len(s.targets), 1, "len(s.targets) == 1")

    @staticmethod
    def test_no_targets_returns_empty() -> None:
        env = _env()
        s = Sender(handler_targets=(), env=env, peers=PeerRegistry())
        expect_equal(s.targets, (), "s.targets == ()")


class _TestSenderDispatch:
    @staticmethod
    async def test_text_records_intent() -> None:
        """阶段3:Sender.text() 现在记录 Intent 到 _recorded_intents。."""
        env = _env(source_name="erp_main")  # 避免 echo
        bot = _bot("default")
        peers = PeerRegistry({"default": bot})
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        called: list[str] = []

        def fake_send(content: str, **_kwargs: Any) -> bool:
            called.append(content)
            return True

        bot.send_text = fake_send  # type: ignore[assignment]
        # text() 只记录 Intent, 不实际发送 (返回 None)
        await s.text("hello")
        expect_equal(len(s.intents()), 1, "len(s.intents()) == 1")
        # apply_intents 实际发送
        result = await apply_intents(s.intents(), peers=peers)
        expect_equal(result.succeeded, 1, "result.succeeded == 1")
        expect_equal(called, ["hello"], 'called == ["hello"]')

    @staticmethod
    async def test_window_propagated_to_bot_peer() -> None:
        """P0-1 验证:apply_intents 必须把 Target.window 透传到 BotInstance.send_text。."""
        env = _env(source_name="other")
        bot = _bot("default")
        peers = PeerRegistry({"default": bot})
        targets = [Target(kind="bot", name="default", window="ops")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        captured: dict[str, Any] = {}

        def fake_send(_content: str, **kwargs: Any) -> bool:
            captured["window"] = kwargs.get("window")
            return True

        bot.send_text = fake_send  # type: ignore[assignment]
        await s.text("hi")
        await apply_intents(s.intents(), peers=peers)
        expect_equal(captured["window"], "ops", 'captured["window"] == "ops"')

    @staticmethod
    async def test_message_type_propagated_to_erp_peer() -> None:
        """P0-2 验证:apply_intents 必须把 Target.message_type 透传到 ErpInstance。."""
        env = _env(source_name="other")
        erp = _FakePeer("erp_a")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a", message_type="erp.order_reply")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        captured: dict[str, Any] = {}

        def fake_send(_content: str, **kwargs: Any) -> bool:
            captured["message_type"] = kwargs.get("message_type")
            return True

        erp.send_text = fake_send  # type: ignore[assignment]
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        expect_equal(result.succeeded, 1, "result.succeeded == 1")
        expect_equal(
            captured["message_type"],
            "erp.order_reply",
            'captured["message_type"] == "erp.order_reply"',
        )

    @staticmethod
    async def test_failure_captured() -> None:
        env = _env(source_name="erp_main")
        bot = _bot("default")
        peers = PeerRegistry({"default": bot})
        targets = [Target(kind="bot", name="default")]
        s = Sender(handler_targets=targets, env=env, peers=peers)

        def fake_send(_content: str, **_kwargs: Any) -> bool:
            return False

        bot.send_text = fake_send  # type: ignore[assignment]
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        expect_equal(result.failed, 1, "result.failed == 1")
        expect_in("default", result.errors, '"default" in result.errors')

    @staticmethod
    async def test_erp_target_with_at_raises() -> None:
        env = _env(source_name="somewhere")
        erp = _FakePeer("erp_a")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        with pytest.raises(NotSupportedForErpError):
            await s.text("hi", at=["13800000000"])

    @staticmethod
    async def test_erp_target_with_is_at_all_raises() -> None:
        env = _env(source_name="somewhere")
        erp = _FakePeer("erp_a")
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        with pytest.raises(NotSupportedForErpError):
            await s.text("hi", is_at_all=True)

    @staticmethod
    async def test_erp_target_without_at_ok() -> None:
        env = _env(source_name="somewhere")
        erp = _FakePeer("erp_a", result=False)
        peers = PeerRegistry({"erp_a": erp})
        targets = [Target(kind="erp", name="erp_a")]
        s = Sender(handler_targets=targets, env=env, peers=peers)
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        expect_equal(result.failed, 1, "未连接的 ERP 应记录一次失败")

    @staticmethod
    async def test_multi_target_concurrent() -> None:
        env = _env(source_name="somewhere")
        b1, b2 = _bot("a"), _bot("b")
        peers = PeerRegistry({"a": b1, "b": b2})
        targets = [Target(kind="bot", name="a"), Target(kind="bot", name="b")]
        s = Sender(handler_targets=targets, env=env, peers=peers)

        def ok(_content: str, **_kwargs: Any) -> bool:
            return True

        b1.send_text = ok  # type: ignore[assignment]
        b2.send_text = ok  # type: ignore[assignment]
        await s.text("hi")
        result = await apply_intents(s.intents(), peers=peers)
        expect_equal(result.succeeded, 2, "result.succeeded == 2")

    @staticmethod
    async def test_reply_to_auto_added() -> None:
        env = _env(source_name="somewhere")
        env = Envelope(
            type=env.type,
            source=env.source,
            msg_kind=env.msg_kind,
            text=env.text,
            reply_to=Target(kind="bot", name="admin"),
        )
        bot = _bot("admin")
        peers = PeerRegistry({"admin": bot})
        s = Sender(handler_targets=(), env=env, peers=peers)

        def ok(_content: str, **_kwargs: Any) -> bool:
            return True

        bot.send_text = ok  # type: ignore[assignment]
        await s.text("hello")
        result = await apply_intents(s.intents(), peers=peers)
        expect_equal(result.succeeded, 1, "result.succeeded == 1")
        expect_equal(
            s.targets,
            (Target(kind="bot", name="admin"),),
            's.targets == (Target(kind="bot", name="admin"),)',
        )


# ---------------------------------------------------------------------------
# Matching 调度
# ---------------------------------------------------------------------------


class _TestHandlerGroup:
    @staticmethod
    def _build(*objs: Any) -> tuple[HandlerGroup, dict[str, Any], PeerRegistry]:
        deps: dict[str, Any] = {}
        group = HandlerGroup()
        for o in objs:
            group.add(o)
        peers = PeerRegistry()
        return group, deps, peers

    @staticmethod
    async def test_priority_order() -> None:
        order: list[str] = []

        @handler(rules=[KeywordRule("ping")], name="hi", priority=10, block=True)
        def hi(_env: Envelope, _send: Any) -> None:
            order.append("hi")

        @handler(rules=[KeywordRule("ping")], name="lo", priority=50, block=True)
        def lo(_env: Envelope, _send: Any) -> None:
            order.append("lo")

        group, deps, peers = _TestHandlerGroup._build(hi, lo)
        env = _env(text="ping")
        outcomes = await group.dispatch(env, peers=peers, deps=deps)
        expect_equal(order, ["hi"], "block handler 命中后应停止")
        expect_equal(len(outcomes), 1, "len(outcomes) == 1")

    @staticmethod
    async def test_block_false_runs_all() -> None:
        order: list[str] = []

        @handler(rules=[KeywordRule("ping")], name="a", priority=10, block=False)
        def a(_env: Envelope, _send: Any) -> None:
            order.append("a")

        @handler(rules=[KeywordRule("ping")], name="b", priority=20, block=False)
        def b(_env: Envelope, _send: Any) -> None:
            order.append("b")

        group, deps, peers = _TestHandlerGroup._build(a, b)
        env = _env(text="ping")
        outcomes = await group.dispatch(env, peers=peers, deps=deps)
        expect_equal(set(order), {"a", "b"}, 'set(order) == {"a", "b"}')
        expect_equal(len(outcomes), 2, "len(outcomes) == 2")

    @staticmethod
    async def test_sources_filter() -> None:
        called = []

        @handler(rules=[KeywordRule("hi")], sources=[SourceKind.ERP], name="only_erp")
        def fn(_env: Envelope, _send: Any) -> None:
            called.append("erp")

        @handler(rules=[KeywordRule("hi")], sources=[SourceKind.DINGTALK], name="only_dt")
        def fn2(_env: Envelope, _send: Any) -> None:
            called.append("dt")

        group = HandlerGroup()
        group.add(fn)
        group.add(fn2)
        peers = PeerRegistry()

        env = _env(text="hi", source_kind=SourceKind.DINGTALK)
        await group.dispatch(env, peers=peers, deps={})
        expect_equal(called, ["dt"], 'called == ["dt"]')

    @staticmethod
    async def test_source_names_filter() -> None:
        called = []

        @handler(rules=[KeywordRule("hi")], source_names=["bot_a"], name="a_only")
        def fn(_env: Envelope, _send: Any) -> None:
            called.append("a")

        group = HandlerGroup()
        group.add(fn)
        peers = PeerRegistry()

        env = _env(text="hi", source_name="bot_b")
        outcomes = await group.dispatch(env, peers=peers, deps={})
        expect_equal(called, [], "called == []")
        expect_equal(outcomes, [], "outcomes == []")

    @staticmethod
    async def test_no_match_returns_empty() -> None:
        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any) -> None:
            pass

        group = HandlerGroup()
        group.add(fn)
        outcomes = await group.dispatch(_env(text="bye"), peers=PeerRegistry(), deps={})
        expect_equal(outcomes, [], "outcomes == []")

    @staticmethod
    async def test_handler_error_captured() -> None:
        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any) -> Never:
            msg = "boom"
            raise RuntimeError(msg)

        group = HandlerGroup()
        group.add(fn)
        outcomes = await group.dispatch(_env(text="hi"), peers=PeerRegistry(), deps={})
        expect_equal(len(outcomes), 1, "len(outcomes) == 1")
        expect_not_none(outcomes[0].error, "失败结果应包含异常")
        expect_true(
            isinstance(outcomes[0].error, RuntimeError),
            "isinstance(outcomes[0].error, RuntimeError)",
        )

    @staticmethod
    async def test_deps_injected() -> None:
        seen: list[int] = []

        @handler(rules=[KeywordRule("hi")], deps=["usecase"])
        def fn(_env: Envelope, _send: Any, *, usecase: Any) -> None:
            seen.append(usecase.value)

        class UC:
            value = 42

        group = HandlerGroup()
        group.add(fn)
        await group.dispatch(_env(text="hi"), peers=PeerRegistry(), deps={"usecase": UC()})
        expect_equal(seen, [42], "seen == [42]")

    @staticmethod
    async def test_hop_limit() -> None:
        @handler(rules=[KeywordRule("hi")])
        def fn(_env: Envelope, _send: Any) -> None:
            pass

        group = HandlerGroup()
        group.add(fn)
        env = _env(text="hi").with_hop(HOP_LIMIT)
        outcomes = await group.dispatch(env, peers=PeerRegistry(), deps={})
        expect_equal(len(outcomes), 1, "len(outcomes) == 1")
        expect_equal(
            outcomes[0].handler_name, "__hop_limit__", 'outcomes[0].handler_name == "__hop_limit__"'
        )

    @staticmethod
    async def test_hop_count_incremented_for_handler() -> None:
        """P0-3 验证:HandlerGroup._invoke 必须在调 handler 前 with_hop(+1)。."""
        captured: list[Envelope] = []

        @handler(rules=[KeywordRule("hi")])
        def fn(env: Envelope, _send: Any) -> None:
            captured.append(env)

        group = HandlerGroup()
        group.add(fn)
        env = _env(text="hi")  # hop_count=0
        await group.dispatch(env, peers=PeerRegistry(), deps={})
        expect_equal(len(captured), 1, "len(captured) == 1")
        # 入 handler 时 hop_count 应已 +1
        expect_equal(captured[0].hop_count, 1, "captured[0].hop_count == 1")

    @staticmethod
    async def test_hop_increment_chain() -> None:
        """多 handler 链路每次都 +1。."""
        captured_hops: list[int] = []

        @handler(rules=[KeywordRule("hi")], block=False)
        def a(env: Envelope, _send: Any) -> None:
            captured_hops.append(env.hop_count)

        @handler(rules=[KeywordRule("hi")], block=False)
        def b(env: Envelope, _send: Any) -> None:
            captured_hops.append(env.hop_count)

        group = HandlerGroup()
        group.add(a)
        group.add(b)
        await group.dispatch(_env(text="hi"), peers=PeerRegistry(), deps={})
        expect_equal(sorted(captured_hops), [1, 1], "sorted(captured_hops) == [1, 1]")

    @staticmethod
    async def test_rule_match_passed_to_env() -> None:
        captured_match = []

        @handler(rules=[RegexRule(r"^/cmd\s+(\S+)")], name="cmd")
        def fn(env: Envelope, _send: Any) -> None:
            captured_match.append(env.match)

        group = HandlerGroup()
        group.add(fn)
        await group.dispatch(_env(text="/cmd hello"), peers=PeerRegistry(), deps={})
        expect_equal(len(captured_match), 1, "len(captured_match) == 1")
        expect_not_none(captured_match[0], "规则匹配结果应传入 Envelope")
        match = captured_match[0]
        expect_not_none(match, "规则匹配结果应可读取")
        expect_equal(match.group(1), "hello", 'captured_match[0].group(1) == "hello"')


TestCallHandler = _TestCallHandler
TestHandlerDecorator = _TestHandlerDecorator
TestHandlerGroup = _TestHandlerGroup
TestSenderDispatch = _TestSenderDispatch
TestSenderTargets = _TestSenderTargets
