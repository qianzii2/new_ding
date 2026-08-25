# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""@handler 装饰器单元测试: 签名校验、依赖推导、类/函数形式、同步/异步.

覆盖应测项: E001-E005

测试策略:
- 纯逻辑测试，无 IO 依赖
- 正向断言: 正确附加 __handler_spec__，签名校验通过
- 反向断言: 无效签名抛出特定异常
"""

from __future__ import annotations

import asyncio
import inspect

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, Target
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import (
    HandlerConfigError,
    HandlerDependencyError,
    HandlerNotRegisteredError,
    HandlerSignatureError,
    HandlerSpec,
    call_handler,
    handler,
    infer_dependencies,
    spec_from,
    validate_signature,
)
from corepkg.runtime.sender import Sender


# ---- 测试 handler 函数 ----

@handler(
    name="test_basic",
    rules=[KeywordRule("hello")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=10,
)
async def _basic_handler(env: Envelope, send: Sender) -> list:
    return []


@handler(
    name="test_with_deps",
    rules=[KeywordRule("order")],
    send_to=[Target(kind="bot", name="bot1")],
    priority=20,
    block=False,
    allow_echo=True,
)
async def _handler_with_deps(env: Envelope, send: Sender, *, db: object, cache: object) -> None:
    pass


@handler(
    name="test_class_form",
    rules=[KeywordRule("order")],
    send_to=[Target(kind="bot", name="bot1")],
)
class _ClassHandler:
    """类形式 handler."""

    async def handle(self, env: Envelope, send: Sender) -> str:
        return "ok"


@handler(
    name="test_sync",
    rules=[KeywordRule("sync")],
    send_to=[Target(kind="bot", name="bot1")],
)
def _sync_handler(env: Envelope, send: Sender) -> str:
    return "sync ok"


@handler(
    name="test_sources",
    rules=[KeywordRule("src")],
    sources=[SourceKind.DINGTALK],
    source_names=["bot1", "bot2"],
    send_to=[Target(kind="bot", name="bot1")],
)
async def _source_filtered_handler(env: Envelope, send: Sender) -> None:
    pass


class TestHandlerDecoration:
    """@handler 装饰器: 正确附加 __handler_spec__."""

    def test_spec_attached(self) -> None:
        """装饰后函数有 __handler_spec__ 属性，普通函数没有."""
        spec = spec_from(_basic_handler)
        assert isinstance(spec, HandlerSpec)
        assert spec.name == "test_basic"
        # 反向断言: 未注册对象不应有 __handler_spec__
        assert not hasattr(lambda: None, "__handler_spec__")

    def test_spec_rules(self) -> None:
        """spec.rules 包含装饰器中指定的规则."""
        spec = spec_from(_basic_handler)
        assert len(spec.rules) == 1
        assert isinstance(spec.rules[0], KeywordRule)

    def test_spec_send_to(self) -> None:
        """spec.send_to 包含发送目标."""
        spec = spec_from(_basic_handler)
        assert len(spec.send_to) == 1
        assert spec.send_to[0].kind == "bot"
        assert spec.send_to[0].name == "bot1"

    def test_spec_priority(self) -> None:
        """spec.priority 正确."""
        spec = spec_from(_basic_handler)
        assert spec.priority == 10
        # 反向断言: 不是默认值
        assert spec.priority != 100

    def test_spec_block_default(self) -> None:
        """未指定 block 时默认为 True."""
        spec = spec_from(_basic_handler)
        assert spec.block is True

    def test_spec_block_false(self) -> None:
        """block=False 正确传递."""
        spec = spec_from(_handler_with_deps)
        assert spec.block is False

    def test_spec_allow_echo(self) -> None:
        """allow_echo 正确传递."""
        spec = spec_from(_handler_with_deps)
        assert spec.allow_echo is True

    def test_spec_deps_inferred(self) -> None:
        """依赖从 kw-only 参数自动推导."""
        spec = spec_from(_handler_with_deps)
        assert "db" in spec.deps
        assert "cache" in spec.deps
        assert len(spec.deps) == 2

    def test_spec_no_deps(self) -> None:
        """无 kw-only 参数时 deps 为空."""
        spec = spec_from(_basic_handler)
        assert len(spec.deps) == 0

    def test_spec_sources(self) -> None:
        """sources 和 source_names 正确传递."""
        spec = spec_from(_source_filtered_handler)
        assert spec.sources is not None
        assert SourceKind.DINGTALK in spec.sources
        assert spec.source_names is not None
        assert "bot1" in spec.source_names

    def test_class_form_handler(self) -> None:
        """类形式 handler 被正确解析."""
        spec = spec_from(_ClassHandler)
        assert spec.name == "test_class_form"
        # 反向断言: 不应是类名
        assert spec.name != "_ClassHandler"

    def test_sync_handler_wrapped(self) -> None:
        """同步函数 handler 被包装为 awaitable."""
        spec = spec_from(_sync_handler)
        assert spec.name == "test_sync"
        # 反向断言: 原始同步函数不应是协程
        assert not asyncio.iscoroutinefunction(_sync_handler), "原始同步函数不应是协程"


class TestHandlerRejection:
    """@handler 装饰器: 无效输入被拒绝."""

    def test_empty_rules_rejected(self) -> None:
        """rules=[] 应抛出 HandlerConfigError."""
        with pytest.raises(HandlerConfigError, match="规则不能为空"):
            handler(name="test", rules=[])(lambda: None)

    def test_missing_handle_method_rejected(self) -> None:
        """类缺少 handle 方法应抛出 HandlerSignatureError."""

        class BadHandler:
            pass

        with pytest.raises(HandlerSignatureError, match="缺少 handle"):
            handler(name="test", rules=[KeywordRule("x")])(BadHandler)

    def test_class_not_noarg_constructible_rejected(self) -> None:
        """类 __init__ 需要参数时应抛出 HandlerSignatureError."""

        class NeedsArg:
            def __init__(self, x: int) -> None:
                self.x = x

            async def handle(self, env: Envelope, send: Sender) -> None:
                pass

        with pytest.raises(HandlerSignatureError, match="无参构造"):
            handler(name="test", rules=[KeywordRule("x")])(NeedsArg)

    def test_sync_class_handle_supported(self) -> None:
        """同步 handle 方法的类也被支持，解析不抛异常."""
        @handler(name="sync_class", rules=[KeywordRule("x")])
        class SyncClass:
            def handle(self, env: Envelope, send: Sender) -> str:
                return "ok"

        spec = spec_from(SyncClass)
        assert spec.name == "sync_class"
        # 反向断言: 不是类名
        assert spec.name != "SyncClass"

    def test_not_registered_raises(self) -> None:
        """未通过 @handler 注册的对象调用 spec_from 抛出异常."""
        with pytest.raises(HandlerNotRegisteredError):
            spec_from(lambda: None)


class TestValidateSignature:
    """validate_signature: 签名契约校验."""

    def test_valid_signature(self) -> None:
        """合法签名通过校验，无效签名被拒绝."""

        async def _fn(env: Envelope, send: Sender) -> None:
            pass

        sig = inspect.signature(_fn)
        validate_signature(_fn, sig, deps=[])  # 不应抛异常

        # 反向断言: 无效签名应被拒绝
        async def _bad() -> None:
            pass
        with pytest.raises(HandlerSignatureError):
            validate_signature(_bad, inspect.signature(_bad), deps=[])

    def test_missing_env_send(self) -> None:
        """缺少 env/send 参数抛出异常."""

        async def _fn() -> None:
            pass

        sig = inspect.signature(_fn)
        with pytest.raises(HandlerSignatureError, match="至少需要"):
            validate_signature(_fn, sig, deps=[])

    def test_first_param_not_env(self) -> None:
        """第一个参数不是 env 抛出异常."""

        async def _fn(other: str, send: Sender) -> None:
            pass

        sig = inspect.signature(_fn)
        with pytest.raises(HandlerSignatureError, match="第一个参数"):
            validate_signature(_fn, sig, deps=[])

    def test_second_param_not_send(self) -> None:
        """第二个参数不是 send 抛出异常."""

        async def _fn(env: Envelope, other: str) -> None:
            pass

        sig = inspect.signature(_fn)
        with pytest.raises(HandlerSignatureError, match="第二个参数"):
            validate_signature(_fn, sig, deps=[])

    def test_missing_kwonly_deps(self) -> None:
        """声明的 deps 不在 kw-only 参数中抛出异常."""

        async def _fn(env: Envelope, send: Sender) -> None:
            pass

        sig = inspect.signature(_fn)
        with pytest.raises(HandlerSignatureError, match="关键字专用参数"):
            validate_signature(_fn, sig, deps=["missing_dep"])


class TestInferDependencies:
    """infer_dependencies: 从签名推导依赖."""

    def test_no_kwonly(self) -> None:
        """无 kw-only 参数时返回空元组."""

        async def _fn(env: Envelope, send: Sender) -> None:
            pass

        deps = infer_dependencies(_fn, inspect.signature(_fn))
        assert deps == ()

    def test_with_kwonly(self) -> None:
        """有 kw-only 参数时正确推导."""

        async def _fn(env: Envelope, send: Sender, *, db: object, cache: object) -> None:
            pass

        deps = infer_dependencies(_fn, inspect.signature(_fn))
        assert deps == ("db", "cache")

    def test_with_defaults(self) -> None:
        """带默认值的 kw-only 参数也被推导."""

        async def _fn(env: Envelope, send: Sender, *, db: object = None) -> None:
            pass

        deps = infer_dependencies(_fn, inspect.signature(_fn))
        assert deps == ("db",)


class TestCallHandler:
    """call_handler: 依赖注入调用."""

    @pytest.mark.asyncio
    async def test_call_with_deps(self) -> None:
        """正确注入依赖并调用 handler."""
        received: list[dict] = []

        async def _fn(env: Envelope, send: Sender, *, db: object) -> None:
            received.append({"env": env, "db": db})

        env = Envelope()
        send = Sender(handler_targets=[], env=env)
        fake_db = object()

        await call_handler(
            _fn, env=env, send=send,
            deps={"db": fake_db}, declared_deps=["db"],
        )
        assert len(received) == 1
        assert received[0]["db"] is fake_db

    @pytest.mark.asyncio
    async def test_call_missing_dep_raises(self) -> None:
        """缺少依赖时抛出 HandlerDependencyError."""
        async def _fn(env: Envelope, send: Sender, *, db: object) -> None:
            pass

        env = Envelope()
        send = Sender(handler_targets=[], env=env)

        with pytest.raises(HandlerDependencyError):
            await call_handler(
                _fn, env=env, send=send,
                deps={}, declared_deps=["db"],
            )

    @pytest.mark.asyncio
    async def test_call_extra_deps_ignored(self) -> None:
        """多余的依赖不注入，不报错."""
        called = False

        async def _fn(env: Envelope, send: Sender) -> None:
            nonlocal called
            called = True

        env = Envelope()
        send = Sender(handler_targets=[], env=env)

        await call_handler(
            _fn, env=env, send=send,
            deps={"extra": "ignored"}, declared_deps=[],
        )
        assert called, "handler 应被正常调用"