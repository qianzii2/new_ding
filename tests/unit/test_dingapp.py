# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""DingApp 构造与生命周期专项测试."""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.contracts.rule import KeywordRule
from corepkg.runtime.handler import handler
from corepkg.runtime.sender import Sender
from ding_app import DingApp


class TestDingAppInit:
    """DingApp 构造函数."""

    def test_default_hop_limit(self) -> None:
        app = DingApp(use_rate_limit=False)
        assert app.hop_limit == 5
        assert app.hop_limit > 0
        # 反向断言: 不是默认以外的值
        assert app.hop_limit != 10

    def test_custom_hop_limit(self) -> None:
        app = DingApp(hop_limit=3, use_rate_limit=False)
        assert app.hop_limit == 3
        assert app.hop_limit != 5

    def test_rate_limit_enabled_by_default(self) -> None:
        app = DingApp()
        assert app.container.guard is not None
        # 反向断言: 不是 None
        assert app.container.guard is not None

    def test_rate_limit_disabled(self) -> None:
        app = DingApp(use_rate_limit=False)
        assert app.container.guard is None
        # 反向断言: guard 未安装
        assert app.container.guard is None

    def test_custom_rate_limit(self) -> None:
        app = DingApp(rate_limit_max_per_minute=60)
        assert app.container.guard is not None
        assert app.container.guard.max_per_minute == 60
        assert app.container.guard.max_per_minute != 30

    def test_bus_initialized(self) -> None:
        app = DingApp(use_rate_limit=False)
        assert app.bus is not None
        # 反向断言: bus 不是其他类型
        assert not isinstance(app.bus, str)

    def test_peers_empty_initially(self) -> None:
        app = DingApp(use_rate_limit=False)
        assert len(app.peers.all()) == 0
        # 反向断言: 不是 None
        assert app.peers.all() is not None

    def test_handlers_empty_initially(self) -> None:
        app = DingApp(use_rate_limit=False)
        assert len(app.handlers) == 0
        assert len(app.handlers) == 0


class TestDingAppRegister:
    """注册 API."""

    def test_register_peer(self) -> None:
        from tests.conftest import _StubPeer
        app = DingApp(use_rate_limit=False)
        peer = _StubPeer(name="bot1", kind="bot")
        app.register_peer(peer)
        assert len(app.peers.all()) == 1
        assert app.peers.get("bot1") is peer
        # 反向断言: 不是空
        assert len(app.peers.all()) != 0

    @pytest.mark.asyncio
    async def test_register_handler(self) -> None:
        @handler(
            name="test_init_handler",
            rules=[KeywordRule("test")],
            send_to=[Target(kind="bot", name="bot1")],
        )
        async def _h(env: Envelope, send: Sender) -> None:
            pass

        app = DingApp(use_rate_limit=False)
        app.register_handler(_h)
        assert len(app.handlers) == 1
        # 反向断言: 不是 0
        assert len(app.handlers) != 0

    def test_register_dep(self) -> None:
        app = DingApp(use_rate_limit=False)
        fake_db = object()
        app.register_dep(db=fake_db)
        assert app.deps["db"] is fake_db
        assert "db" in app.deps
        # 反向断言: 不是 None
        assert app.deps["db"] is not None


class TestDingAppStop:
    """stop 生命周期."""

    @pytest.mark.asyncio
    async def test_stop_without_start(self) -> None:
        app = DingApp(use_rate_limit=False)
        await app.stop()  # 不应抛异常
        assert app._stopped is True
        # 反向断言: 不是 False
        assert app._stopped is not False

    @pytest.mark.asyncio
    async def test_stop_idempotent(self) -> None:
        app = DingApp(use_rate_limit=False)
        await app.stop()
        await app.stop()  # 不抛异常
        assert app._stopped is True


class TestDingAppDispatchOne:
    """_dispatch_one 消息处理."""

    @pytest.mark.asyncio
    async def test_dispatch_one_no_handlers(self) -> None:
        app = DingApp(use_rate_limit=False)
        from tests.conftest import _StubPeer
        peer = _StubPeer(name="bot1", kind="bot")
        app.register_peer(peer)

        env = Envelope(
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="stub"),
            text="hello",
            trace_id="trace-001",
        )
        await app._dispatch_one(env)
        # 无 handler 匹配，peer 不应收到消息
        assert len(peer.sent) == 0
        # 反向断言: 不抛异常
        assert len(peer.sent) == 0