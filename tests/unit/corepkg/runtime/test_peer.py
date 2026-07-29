# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Peer 和 PeerRegistry 单元测试."""

from __future__ import annotations

import pytest

from corepkg.runtime.peer import Peer, PeerRegistry
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_true,
)

# ---------------------------------------------------------------------------
# Peer ABC 测试
# ---------------------------------------------------------------------------


class _TestPeerABC:
    @staticmethod
    def test_peer_is_abstract() -> None:
        """Peer 是抽象基类，不能直接实例化."""
        with pytest.raises(TypeError):
            Peer()

    @staticmethod
    def test_peer_has_name_attribute() -> None:
        """验证 Peer 有 name 属性."""
        # name 是一个类属性，默认为空字符串
        assert hasattr(Peer, "name")


class _TestFakePeer:
    """测试用的 FakePeer 实现."""

    @staticmethod
    def test_fake_peer_basic() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str = "test") -> None:
                self.name = name

            async def send_text(
                self, content: str, *, at: list[str] | None = None, is_at_all: bool = False, **kw
            ) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        peer = FakePeer(name="test_peer")
        expect_equal(peer.name, "test_peer")


# ---------------------------------------------------------------------------
# PeerRegistry 测试
# ---------------------------------------------------------------------------


class _TestPeerRegistryBasics:
    @staticmethod
    def test_empty_registry() -> None:
        registry = PeerRegistry()
        expect_equal(len(registry.all()), 0, "空注册表")

    @staticmethod
    def test_init_with_peers() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        p1 = FakePeer("peer1")
        registry = PeerRegistry({"peer1": p1})
        expect_equal(len(registry.all()), 1)


class _TestPeerRegistryRegister:
    @staticmethod
    def test_register_peer() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        registry = PeerRegistry()
        peer = FakePeer("test_peer")
        registry.register(peer)
        expect_equal(registry.get("test_peer").name, "test_peer")

    @staticmethod
    def test_register_duplicate_raises() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        registry = PeerRegistry()
        peer = FakePeer("test_peer")
        registry.register(peer)

        with pytest.raises(ValueError, match="已注册"):
            registry.register(peer)

    @staticmethod
    def test_register_different_peers_same_name_raises() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        registry = PeerRegistry()
        registry.register(FakePeer("peer1"))
        with pytest.raises(ValueError, match="已注册"):
            registry.register(FakePeer("peer1"))


class _TestPeerRegistryGet:
    @staticmethod
    def test_get_existing_peer() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        registry = PeerRegistry()
        peer = FakePeer("test_peer")
        registry.register(peer)

        retrieved = registry.get("test_peer")
        expect_equal(retrieved.name, "test_peer")

    @staticmethod
    def test_get_missing_peer_raises() -> None:
        registry = PeerRegistry()
        with pytest.raises(KeyError, match="未注册"):
            registry.get("nonexistent")


class _TestPeerRegistryAll:
    @staticmethod
    def test_all_returns_copy() -> None:
        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        registry = PeerRegistry()
        registry.register(FakePeer("peer1"))
        registry.register(FakePeer("peer2"))

        all_peers = registry.all()
        expect_equal(len(all_peers), 2)
        expect_equal(set(all_peers.keys()), {"peer1", "peer2"})

    @staticmethod
    def test_all_returns_shallow_copy() -> None:
        """验证 all() 返回的是浅拷贝，修改不会影响原始注册表."""

        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        registry = PeerRegistry()
        registry.register(FakePeer("peer1"))

        all_peers = registry.all()
        all_peers.clear()  # 修改副本

        # 原始注册表不变
        expect_equal(len(registry.all()), 1)


# ---------------------------------------------------------------------------
# 集成测试
# ---------------------------------------------------------------------------


class _TestPeerRegistryIntegration:
    @staticmethod
    def test_full_lifecycle() -> None:
        """测试完整生命周期：注册、获取、列出."""

        class FakePeer(Peer):
            def __init__(self, name: str) -> None:
                self.name = name

            async def send_text(self, content: str, **kw) -> bool:
                return True

            async def send_image(self, path_or_url: str, **kw) -> bool:
                return True

            async def send_file(self, path: str, **kw) -> bool:
                return True

            async def stop(self) -> None:
                pass

        # 创建并填充注册表
        registry = PeerRegistry()
        p1 = FakePeer("bot1")
        p2 = FakePeer("erp1")

        registry.register(p1)
        registry.register(p2)

        # 验证获取
        expect_equal(registry.get("bot1").name, "bot1")
        expect_equal(registry.get("erp1").name, "erp1")

        # 验证全部
        all_peers = registry.all()
        expect_equal(len(all_peers), 2)
        expect_true("bot1" in all_peers, "bot1 应该在 all_peers 中")
        expect_true("erp1" in all_peers, "erp1 应该在 all_peers 中")


# ---------------------------------------------------------------------------
# MissingSDK 测试
# ---------------------------------------------------------------------------


class _TestMissingSDK:
    @staticmethod
    def test_missing_sdk_repr() -> None:
        from corepkg.runtime.peer import _MissingSDK

        try:
            raise ImportError("test")
        except ImportError as exc:
            stub = _MissingSDK("BotInstance", exc)
            repr_str = repr(stub)
            expect_equal(repr_str, "<MissingSDK BotInstance>")

    @staticmethod
    def test_missing_sdk_call_raises() -> None:
        from corepkg.runtime.peer import _MissingSDK

        try:
            raise ImportError("test")
        except ImportError as exc:
            stub = _MissingSDK("BotInstance", exc)
            with pytest.raises(ImportError, match="alibabacloud_dingtalk"):
                stub()


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestPeerABC = _TestPeerABC
TestFakePeer = _TestFakePeer
TestPeerRegistryBasics = _TestPeerRegistryBasics
TestPeerRegistryRegister = _TestPeerRegistryRegister
TestPeerRegistryGet = _TestPeerRegistryGet
TestPeerRegistryAll = _TestPeerRegistryAll
TestPeerRegistryIntegration = _TestPeerRegistryIntegration
TestMissingSDK = _TestMissingSDK
