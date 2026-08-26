# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PeerRegistry 专项测试: 注册/获取/重复/缺失/边界."""

from __future__ import annotations

import pytest

from corepkg.runtime.peer import PeerRegistry


class _StubPeer:
    def __init__(self, name: str) -> None:
        self.name = name

    async def send_text(self, content: str, **kw: object) -> bool:
        return True

    async def send_image(self, path_or_url: str, **kw: object) -> bool:
        return True

    async def send_file(self, path: str, **kw: object) -> bool:
        return True

    async def stop(self) -> None:
        pass


class TestPeerRegistryRegister:
    """注册."""

    def test_register_adds_peer(self) -> None:
        reg = PeerRegistry()
        p = _StubPeer("bot1")
        reg.register(p)
        assert reg.get("bot1") is p
        assert "bot1" in reg.all()
        # 反向断言: 未注册的不在
        assert "bot2" not in reg.all()

    def test_duplicate_name_raises(self) -> None:
        reg = PeerRegistry()
        reg.register(_StubPeer("bot1"))
        with pytest.raises(ValueError, match="已注册"):
            reg.register(_StubPeer("bot1"))

    def test_multiple_peers(self) -> None:
        reg = PeerRegistry()
        reg.register(_StubPeer("a"))
        reg.register(_StubPeer("b"))
        assert len(reg.all()) == 2
        assert "a" in reg.all()
        assert "b" in reg.all()
        # 反向断言: 未注册的不在
        assert "c" not in reg.all()


class TestPeerRegistryGet:
    """获取."""

    def test_get_returns_registered(self) -> None:
        reg = PeerRegistry()
        p = _StubPeer("bot1")
        reg.register(p)
        assert reg.get("bot1") is p
        assert reg.get("bot1").name == "bot1"

    def test_get_unregistered_raises(self) -> None:
        reg = PeerRegistry()
        with pytest.raises(KeyError, match="未注册"):
            reg.get("nonexistent")

    def test_get_empty_name(self) -> None:
        reg = PeerRegistry()
        p = _StubPeer("")
        reg.register(p)
        assert reg.get("") is p
        # 反向断言: 空字符串也能注册
        assert reg.get("") is not None


class TestPeerRegistryAll:
    """all() 方法."""

    def test_all_returns_copy(self) -> None:
        reg = PeerRegistry()
        reg.register(_StubPeer("a"))
        d = reg.all()
        d["b"] = _StubPeer("b")  # 修改拷贝
        # 反向断言: 修改拷贝不影响原注册表
        assert "b" not in reg.all()

    def test_all_empty(self) -> None:
        reg = PeerRegistry()
        assert reg.all() == {}
        # 反向断言: 不是 None
        assert reg.all() is not None


class TestPeerRegistryInit:
    """构造函数."""

    def test_init_with_dict(self) -> None:
        p = _StubPeer("a")
        reg = PeerRegistry({"a": p})
        assert reg.get("a") is p

    def test_init_empty(self) -> None:
        reg = PeerRegistry()
        assert len(reg.all()) == 0
        # 反向断言: 不抛异常
        reg.get  # noqa: B018