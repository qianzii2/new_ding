# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Ports Protocol 类型检查测试."""

from __future__ import annotations

from typing import Any

from corepkg.runtime.ports import (
    Cache,
    CrawlerClient,
    EventStream,
    MessageChannel,
    Storage,
)
from tests.unit.corepkg.asserts import expect_true


class _FakeMessageChannel(MessageChannel):
    """满足 MessageChannel Protocol 的最小实现."""

    name: str = "fake"

    async def send_text(
        self,
        content: str,
        *,
        at: list[str] | None = None,
        is_at_all: bool = False,
        **kw: Any,
    ) -> bool:
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        return True

    async def stop(self) -> None:
        pass


class _FakeEventStream(EventStream):
    """满足 EventStream Protocol 的最小实现."""

    name: str = "fake_stream"

    async def start(
        self,
        on_event: Any,
    ) -> None:
        pass

    async def stop(self) -> None:
        pass


class _FakeCrawlerClient(CrawlerClient):
    """满足 CrawlerClient Protocol 的最小实现."""

    async def fetch(self, url: str, **kw: Any) -> str:
        return ""

    async def parse(self, html: str, selector: str) -> list[dict[str, Any]]:
        return []

    async def screenshot(self, url: str, **kw: Any) -> bytes:
        return b""

    async def evaluate(self, url: str, script: str, **kw: Any) -> Any:
        return None

    async def close(self) -> None:
        pass


class _FakeStorage(Storage):
    """满足 Storage Protocol 的最小实现."""

    async def save(self, key: str, data: Any) -> None:
        pass

    async def load(self, key: str) -> Any | None:
        return None

    async def delete(self, key: str) -> None:
        pass


class _FakeCache(Cache):
    """满足 Cache Protocol 的最小实现."""

    async def get(self, key: str) -> Any | None:
        return None

    async def set(self, key: str, value: Any) -> None:
        pass

    async def delete(self, key: str) -> None:
        pass


class _TestMessageChannelProtocol:
    @staticmethod
    def test_fake_implements_message_channel() -> None:
        """_FakeMessageChannel 应该满足 MessageChannel Protocol."""
        ch: MessageChannel = _FakeMessageChannel()
        expect_true(callable(ch.send_text), "has send_text")
        expect_true(callable(ch.send_image), "has send_image")
        expect_true(callable(ch.send_file), "has send_file")
        expect_true(callable(ch.stop), "has stop")
        expect_true(hasattr(ch, "name"), "has name attribute")


class _TestEventStreamProtocol:
    @staticmethod
    def test_fake_implements_event_stream() -> None:
        """_FakeEventStream 应该满足 EventStream Protocol."""
        stream: EventStream = _FakeEventStream()
        expect_true(callable(stream.start), "has start")
        expect_true(callable(stream.stop), "has stop")
        expect_true(hasattr(stream, "name"), "has name attribute")


class _TestCrawlerClientProtocol:
    @staticmethod
    def test_fake_implements_crawler_client() -> None:
        """_FakeCrawlerClient 应该满足 CrawlerClient Protocol."""
        client: CrawlerClient = _FakeCrawlerClient()
        expect_true(callable(client.fetch), "has fetch")
        expect_true(callable(client.parse), "has parse")
        expect_true(callable(client.screenshot), "has screenshot")
        expect_true(callable(client.evaluate), "has evaluate")
        expect_true(callable(client.close), "has close")


class _TestStorageProtocol:
    @staticmethod
    def test_fake_implements_storage() -> None:
        """_FakeStorage 应该满足 Storage Protocol."""
        storage: Storage = _FakeStorage()
        expect_true(callable(storage.save), "has save")
        expect_true(callable(storage.load), "has load")
        expect_true(callable(storage.delete), "has delete")


class _TestCacheProtocol:
    @staticmethod
    def test_fake_implements_cache() -> None:
        """_FakeCache 应该满足 Cache Protocol."""
        cache: Cache = _FakeCache()
        expect_true(callable(cache.get), "has get")
        expect_true(callable(cache.set), "has set")
        expect_true(callable(cache.delete), "has delete")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestMessageChannelProtocol = _TestMessageChannelProtocol
TestEventStreamProtocol = _TestEventStreamProtocol
TestCrawlerClientProtocol = _TestCrawlerClientProtocol
TestStorageProtocol = _TestStorageProtocol
TestCacheProtocol = _TestCacheProtocol
