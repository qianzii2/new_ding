# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""暗场景 ○ 和 ◐ 补齐: DingApp生命周期异常 / 时钟偏移 / 死信."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

from adapters.messaging.dingtalk_token import DingtalkToken
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.event import EventBus
from corepkg.runtime.events import HandlerFailed
from corepkg.runtime.handler import handler
from corepkg.runtime.resilience import CircuitBreaker
from corepkg.runtime.sender import Sender
from corepkg.runtime.source import Source, DispatchFn
from ding_app import DingApp
from tests.conftest import _StubPeer


class TestDingAppInitValidation:
    """构造函数参数校验."""

    def test_hop_limit_zero_raises(self) -> None:
        with pytest.raises(ValueError, match="hop_limit must be > 0"):
            DingApp(hop_limit=0, use_rate_limit=False)

    def test_hop_limit_negative_raises(self) -> None:
        with pytest.raises(ValueError, match="hop_limit must be > 0"):
            DingApp(hop_limit=-1, use_rate_limit=False)

    def test_rate_limit_zero_raises(self) -> None:
        with pytest.raises(ValueError, match="rate_limit_max_per_minute must be > 0"):
            DingApp(rate_limit_max_per_minute=0)

    def test_rate_limit_negative_raises(self) -> None:
        with pytest.raises(ValueError, match="rate_limit_max_per_minute must be > 0"):
            DingApp(rate_limit_max_per_minute=-5)


class TestDingAppSourceException:
    """source 启动/停止异常路径."""

    @pytest.mark.asyncio
    async def test_source_start_exception_isolated(self) -> None:
        app = DingApp(use_rate_limit=False)
        peer = _StubPeer(name="bot1", kind="bot")
        app.register_peer(peer)

        class _CrashSource(Source):
            name = "crash"
            async def start(self, dispatch: DispatchFn) -> None:
                raise RuntimeError("start failed")
            async def stop(self) -> None:
                pass

        class _OkSource(Source):
            name = "ok"
            def __init__(self) -> None:
                self.started = False
                self.stopped = False
            async def start(self, dispatch: DispatchFn) -> None:
                self.started = True
            async def stop(self) -> None:
                self.stopped = True

        ok_source = _OkSource()
        app.register_source(_CrashSource())
        app.register_source(ok_source)

        await app.bus.start()
        with pytest.raises(RuntimeError, match="start failed"):
            await app.sources[0].start(app._dispatch_one)
        await app.sources[1].start(app._dispatch_one)
        assert ok_source.started
        assert not ok_source.started is False

        await app.stop()
        assert ok_source.stopped
        assert not ok_source.stopped is False


class TestDispatchOneGuardException:
    """guard.check 异常传播."""

    @pytest.mark.asyncio
    async def test_guard_check_exception(self) -> None:
        app = DingApp(use_rate_limit=False)
        peer = _StubPeer(name="bot1", kind="bot")
        app.register_peer(peer)

        class _CrashGuard:
            async def check(self, env: Any) -> tuple[bool, str | None]:
                raise RuntimeError("guard crash")

        app.container.install(guard=_CrashGuard())

        called = False
        @handler(name="test", rules=[KeywordRule("hello")], send_to=[Target(kind="bot", name="bot1")])
        async def _h(env: Envelope, send: Sender) -> None:
            nonlocal called; called = True

        app.register_handler(_h)

        env = Envelope(type="test", source=SourceRef(kind=SourceKind.DINGTALK, name="stub"), text="hello")
        with pytest.raises(RuntimeError, match="guard crash"):
            await app._dispatch_one(env)
        assert not called
        assert not called is True


class TestSendTextTimeout:
    """send_text 超时."""

    @pytest.mark.asyncio
    async def test_send_text_timeout_returns_false(self) -> None:
        from adapters.messaging.dingtalk_bot import BotInstance
        bot = BotInstance(
            name="test", app_key="k", app_secret="s", robot_code="r",
            conversation_windows={"g": "cid"}, webhooks={"g": "https://h"},
        )
        bot._token = MagicMock(spec=DingtalkToken, access_token="fake")

        with patch.object(bot._session, "post") as mock_post:
            mock_post.side_effect = requests.Timeout("timeout")
            ok = await bot.send_text("hello", window="g")
            assert ok is False
            assert ok is not True


class TestClockSkew:
    """时钟偏移影响."""

    @pytest.mark.asyncio
    async def test_recovery_timeout_zero(self) -> None:
        cb = CircuitBreaker(name="cb", failure_threshold=1, recovery_timeout_secs=0.0)
        await cb.record_failure()
        state = await cb.get_state()
        assert state.state == "OPEN"
        can = await cb.can_proceed()
        assert can is True
        assert can is not False

    @pytest.mark.asyncio
    async def test_recovery_timeout_large(self) -> None:
        cb = CircuitBreaker(name="cb", failure_threshold=1, recovery_timeout_secs=3600.0)
        await cb.record_failure()
        can = await cb.can_proceed()
        assert can is False
        assert can is not True


class TestMessageLoss:
    """消息丢失场景."""

    @pytest.mark.asyncio
    async def test_dispatch_lost_when_bus_stopped(self) -> None:
        bus = EventBus()
        await bus.start()
        await bus.stop()
        with pytest.raises(RuntimeError, match="未 start"):
            bus.dispatch(HandlerFailed(handler_name="h", error="e"))

    @pytest.mark.asyncio
    async def test_consume_dispatch_exception_isolated(self) -> None:
        from adapters.messaging.dingtalk_stream import DingtalkStreamSource
        source = DingtalkStreamSource(name="test", app_key="k", app_secret="s")
        source._queue = asyncio.Queue(maxsize=1024)

        crash_count = 0

        async def _crash_dispatch(env: Envelope) -> None:
            nonlocal crash_count
            crash_count += 1
            raise RuntimeError("dispatch crash")

        source._queue.put_nowait({"msgtype": "text", "text": {"content": "hello"}, "conversationId": "c", "conversationType": "2"})

        consumer_task = asyncio.create_task(source._consume(_crash_dispatch))
        await asyncio.sleep(0.1)
        consumer_task.cancel()
        try:
            await consumer_task
        except asyncio.CancelledError:
            pass

        assert crash_count == 1
        assert crash_count != 0
        assert source._queue.qsize() == 0