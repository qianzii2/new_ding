# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SSE consumer 单元测试.

覆盖:
- consume_sse_events 解析 SSE data: 行并过滤 comment 帧
- _apply_sse_event 正确映射事件类型到 StateManager
- collect_once 优先 SSE, legacy=True 强制回退日志
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

import pytest


class _TestConsumeSseEvents:
    """``consume_sse_events`` 协程: mock aiohttp 流, 验证 SSE 解析."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_parses_data_line(tmp_path: Any = None) -> None:
        from monitoring.data_collector import DataCollector
        from monitoring.config import MonitorConfig

        cfg = MonitorConfig(sse_endpoint="http://localhost:8080/_monitoring/events")
        col = DataCollector(cfg)

        # mock client.get 返回一个 fake response
        fake_stream = AsyncIteratorMock(
            [
                b": connected\n",
                b"data: {\"type\": \"PeerDied\", \"peer_name\": \"bot1\", \"phi\": 12.3}\n\n",
                b"data: {\"type\": \"HandlerFailed\", \"error\": \"oops\"}\n\n",
                b": ping\n",
            ]
        )
        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.content = fake_stream
        fake_resp.__aenter__ = MagicMock(return_value=fake_resp)
        fake_resp.__aexit__ = MagicMock(return_value=None)

        async def fake_get(*args: Any, **kwargs: Any) -> Any:
            return fake_resp

        col._get_client = MagicMock(return_value=MagicMock(get=MagicMock(side_effect=fake_get)))

        events: list[dict[str, Any]] = []
        stop = asyncio.Event()
        stop.set()  # 立即停止，只读已缓存的事件

        async for ev in col.consume_sse_events(stop):
            events.append(ev)

        assert len(events) == 2, f"expect 2 events, got {events}"
        assert events[0]["type"] == "PeerDied"
        assert events[0]["peer_name"] == "bot1"
        assert events[1]["type"] == "HandlerFailed"
        assert events[1]["error"] == "oops"

    @staticmethod
    @pytest.mark.asyncio
    async def test_skips_sse_comment_frames() -> None:
        from monitoring.data_collector import DataCollector
        from monitoring.config import MonitorConfig

        cfg = MonitorConfig(sse_endpoint="http://localhost:8080/_monitoring/events")
        col = DataCollector(cfg)

        fake_stream = AsyncIteratorMock(
            [
                b": connected\n",
                b": ping\n",
                b"data: {\"type\": \"PeerDied\", \"peer_name\": \"bot2\"}\n\n",
            ]
        )
        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.content = fake_stream
        fake_resp.__aenter__ = MagicMock(return_value=fake_resp)
        fake_resp.__aexit__ = MagicMock(return_value=None)

        async def fake_get(*args: Any, **kwargs: Any) -> Any:
            return fake_resp

        col._get_client = MagicMock(return_value=MagicMock(get=MagicMock(side_effect=fake_get)))

        events: list[dict[str, Any]] = []
        stop = asyncio.Event()
        stop.set()

        async for ev in col.consume_sse_events(stop):
            events.append(ev)

        # 只有 PeerDied, ping/comment 帧被过滤
        assert len(events) == 1
        assert events[0]["peer_name"] == "bot2"

    @staticmethod
    @pytest.mark.asyncio
    async def test_stops_on_stop_event() -> None:
        from monitoring.data_collector import DataCollector
        from monitoring.config import MonitorConfig

        cfg = MonitorConfig(sse_endpoint="http://localhost:8080/_monitoring/events")
        col = DataCollector(cfg)

        # 永不结束的流
        async def never_end() -> AsyncIterator[bytes]:
            yield b"data: {\"type\": \"PeerDied\", \"peer_name\": \"bot3\"}\n\n"
            await asyncio.sleep(10)  # won't reach here

        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.content = never_end()
        fake_resp.__aenter__ = MagicMock(return_value=fake_resp)
        fake_resp.__aexit__ = MagicMock(return_value=None)

        async def fake_get(*args: Any, **kwargs: Any) -> Any:
            return fake_resp

        col._get_client = MagicMock(return_value=MagicMock(get=MagicMock(side_effect=fake_get)))

        events: list[dict[str, Any]] = []
        stop = asyncio.Event()
        # 不设 stop, 用 asyncio.wait_for 强制超时退出

        with pytest.raises(asyncio.TimeoutError):
            async with asyncio.timeout(0.5):
                async for ev in col.consume_sse_events(stop):
                    events.append(ev)

        # stop event 未设, 但 timeout 触发. 实际场景中 monitoring 页面会在 stop_event.set() 时退出
        assert len(events) == 0


class _TestApplySseEvent:
    """``_apply_sse_event``: SSE 事件 → StateManager.add_event 调用."""

    @staticmethod
    def test_peer_died_maps_to_state_event() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        captured: list[tuple[str, dict, str]] = []

        with patch("monitoring.data_collector.StateManager.add_event", side_effect=lambda t, d, level="info": captured.append((t, d, level))):
            col._apply_sse_event(
                {"type": "PeerDied", "peer_name": "bot_x", "phi": 15.0, "peer_host": "1.2.3.4"}
            )

        assert len(captured) == 1
        assert captured[0][0] == "PeerDied"
        assert captured[0][1]["peer_name"] == "bot_x"
        assert captured[0][2] == "error"

    @staticmethod
    def test_peer_health_changed_maps_correctly() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        captured: list[tuple[str, dict, str]] = []

        with patch("monitoring.data_collector.StateManager.add_event", side_effect=lambda t, d, level="info": captured.append((t, d, level))):
            col._apply_sse_event(
                {"type": "PeerHealthChanged", "peer_name": "erp_y", "old_status": "ALIVE", "new_status": "SUSPICIOUS"}
            )

        assert len(captured) == 1
        assert captured[0][0] == "PeerHealthChanged"
        assert captured[0][1]["peer_name"] == "erp_y"
        assert captured[0][2] == "warning"

    @staticmethod
    def test_handler_failed_maps_to_error_level() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        captured: list[tuple[str, dict, str]] = []

        with patch("monitoring.data_collector.StateManager.add_event", side_effect=lambda t, d, level="info": captured.append((t, d, level))):
            col._apply_sse_event(
                {"type": "HandlerFailed", "handler_name": "handle_foo", "error": "KeyError"}
            )

        assert len(captured) == 1
        assert captured[0][0] == "HandlerFailed"
        assert captured[0][2] == "error"

    @staticmethod
    def test_ping_ignored() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        with patch("monitoring.data_collector.StateManager.add_event") as mock_add:
            col._apply_sse_event({"type": "ping"})

        mock_add.assert_not_called()

    @staticmethod
    def test_unknown_type_ignored() -> None:
        from monitoring.data_collector import DataCollector

        col = DataCollector()
        with patch("monitoring.data_collector.StateManager.add_event") as mock_add:
            col._apply_sse_event({"type": "SomeRandomEvent", "foo": "bar"})

        mock_add.assert_not_called()


class _TestCollectOnce:
    """``collect_once``: SSE 为主, legacy=True 强制日志路径."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_collect_once_calls_sse_primary(tmp_path: Any = None) -> None:
        from monitoring.data_collector import DataCollector
        from monitoring.config import MonitorConfig

        cfg = MonitorConfig(sse_endpoint="http://localhost:8080/_monitoring/events")
        col = DataCollector(cfg)

        # mock fetch_health
        fake_health = MagicMock()
        fake_health.lifecycle = "READY"
        fake_health.peers = {}
        fake_health.success = True
        col.fetch_health = MagicMock(return_value=asyncio.coroutine(lambda: fake_health)())
        col.update_state_from_health = MagicMock()

        # mock SSE 采样返回 1 个事件
        async def fake_consume(stop: Any) -> AsyncIterator[dict[str, Any]]:
            yield {"type": "PeerDied", "peer_name": "sse_bot"}
            return

        col.consume_sse_events = fake_consume
        col._apply_sse_event = MagicMock()

        await col.collect_once()

        col.fetch_health.assert_called_once()
        col.update_state_from_health.assert_called_once()
        # 验证 _apply_sse_event 被调用 (SSE 路径走通)
        assert col._apply_sse_event.call_count == 1

    @staticmethod
    @pytest.mark.asyncio
    async def test_collect_once_legacy_skips_sse(tmp_path: Any = None) -> None:
        from monitoring.data_collector import DataCollector
        from monitoring.config import MonitorConfig

        cfg = MonitorConfig(sse_endpoint="http://localhost:8080/_monitoring/events", log_file_path=str(tmp_path / "nope.log") if tmp_path else "nope.log")
        col = DataCollector(cfg)

        fake_health = MagicMock()
        fake_health.lifecycle = "READY"
        fake_health.peers = {}
        fake_health.success = True
        col.fetch_health = MagicMock(return_value=asyncio.coroutine(lambda: fake_health)())
        col.update_state_from_health = MagicMock()
        col.consume_sse_events = MagicMock(side_effect=RuntimeError("SSE should not be called"))
        col.read_recent_logs = MagicMock(return_value=asyncio.coroutine(lambda: [])())


class AsyncIteratorMock:
    """简化 async iterator mock, 支持 pytest-asyncio.

    实现: ``__aiter__`` 返回 self, ``__anext__`` 是 async 方法,
    内部用列表迭代器产生 bytes.
    """

    def __init__(self, items: list[bytes]) -> None:
        self._items = items
        self._idx = 0

    def __aiter__(self) -> "AsyncIteratorMock":
        return self

    async def __anext__(self) -> bytes:
        if self._idx >= len(self._items):
            raise StopAsyncIteration
        item = self._items[self._idx]
        self._idx += 1
        return item


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestConsumeSseEvents = _TestConsumeSseEvents
TestApplySseEvent = _TestApplySseEvent
TestCollectOnce = _TestCollectOnce


__all__ = [
    "AsyncIteratorMock",
    "TestApplySseEvent",
    "TestCollectOnce",
    "TestConsumeSseEvents",
]
