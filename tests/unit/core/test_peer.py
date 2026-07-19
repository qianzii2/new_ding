"""Peer 层测试。BotInstance 走 mock requests;ErpInstance 走真实 mini ws server。"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import patch, MagicMock

import pytest

# 这些测试需要真实钉钉 SDK 才能构造 BotInstance。
# 没装 SDK 时整个模块 skip(避免 import error 阻塞 pytest 收集)。
pytest.importorskip("alibabacloud_dingtalk", reason="alibabacloud_dingtalk not installed")

from corepkg.runtime.peer import BotInstance, ErpInstance, PeerRegistry


def _make_bot(name: str = "order_bot") -> BotInstance:
    return BotInstance(
        name=name,
        app_key="key",
        app_secret="secret",
        robot_code="robot_code_123",
        conversation_windows={"default": "open_id_1"},
        webhooks={"default": "https://example.com/hook"},
    )


def _make_multi_window_bot() -> BotInstance:
    """多 window bot。webhooks 里两个,SDK channel 两个。"""
    return BotInstance(
        name="multi",
        app_key="k",
        app_secret="s",
        robot_code="r",
        conversation_windows={
            "default": "oc_default",
            "ops": "oc_ops",
        },
        webhooks={
            "default": "https://example.com/hook_default",
            "ops": "https://example.com/hook_ops",
        },
    )


class TestPeerRegistry:
    def test_register_and_get(self) -> None:
        reg = PeerRegistry()
        bot = _make_bot()
        reg.register(bot)
        assert reg.get("order_bot") is bot

    def test_duplicate_raises(self) -> None:
        reg = PeerRegistry()
        bot = _make_bot()
        reg.register(bot)
        try:
            reg.register(bot)
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError")

    def test_missing_raises(self) -> None:
        reg = PeerRegistry()
        try:
            reg.get("missing")
        except KeyError:
            pass
        else:
            raise AssertionError("expected KeyError")


class TestBotInstanceSendText:
    async def test_webhook_called(self) -> None:
        bot = _make_bot()
        with patch.object(bot._session, "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hello", is_at_all=False)
        assert ok is True
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        assert args[0] == "https://example.com/hook"
        body = kwargs["json"]
        assert body["msgtype"] == "text"
        assert body["text"]["content"] == "hello"

    async def test_at_all(self) -> None:
        bot = _make_bot()
        with patch.object(bot._session, "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hi", is_at_all=True)
        assert ok is True
        body = mock_post.call_args.kwargs["json"]
        assert body["at"] == {"isAtAll": True}

    async def test_truncate_long(self) -> None:
        bot = _make_bot()
        with patch.object(bot._session, "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            content = "x" * 3000
            await bot.send_text(content)
        body = mock_post.call_args.kwargs["json"]
        assert len(body["text"]["content"]) == 2048

    async def test_failure_returns_false(self) -> None:
        bot = _make_bot()
        with patch.object(bot._session, "post") as mock_post:
            mock_post.side_effect = RuntimeError("net error")
            ok = await bot.send_text("hi")
        assert ok is False


class TestBotInstanceImageFile:
    async def test_send_image_url_no_upload(self) -> None:
        """非本地路径应跳过 upload。"""
        bot = _make_bot()
        with patch.object(bot, "_upload_file") as mock_upload:
            with patch.object(bot, "_org_group_send") as mock_send:
                mock_send.return_value = True
                ok = await bot.send_image("media_id_abc")
        assert ok is True
        mock_upload.assert_not_called()
        args = mock_send.call_args[0]
        assert "photoURL" in args[2]

    async def test_send_file_requires_path(self) -> None:
        bot = _make_bot()
        try:
            await bot.send_file("not/a/real/path")
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError")


class TestBotInstanceStop:
    async def test_stop_is_noop(self) -> None:
        bot = _make_bot()
        await bot.stop()  # 不应抛


class TestBotInstanceMultiWindow:
    """P0-1 验证:BotInstance 必须按 Target.window 选 webhook。"""

    async def test_default_window_used_when_unspecified(self) -> None:
        bot = _make_multi_window_bot()
        with patch.object(bot._session, "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hi")
        assert ok is True
        args, _ = mock_post.call_args
        # 默认走 "default" key 的 webhook
        assert args[0] == "https://example.com/hook_default"

    async def test_explicit_window_routes_correctly(self) -> None:
        bot = _make_multi_window_bot()
        with patch.object(bot._session, "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hi", window="ops")
        assert ok is True
        args, _ = mock_post.call_args
        # window="ops" → 对应 webhook
        assert args[0] == "https://example.com/hook_ops"

    async def test_unknown_window_returns_false(self) -> None:
        bot = _make_multi_window_bot()
        ok = await bot.send_text("hi", window="nonexistent")
        assert ok is False

    async def test_default_window_override(self) -> None:
        """构造时显式 default_window='ops',未指定 window 时走 ops。"""
        bot = BotInstance(
            name="x",
            app_key="k",
            app_secret="s",
            robot_code="r",
            conversation_windows={"a": "oc_a", "b": "oc_b"},
            webhooks={"a": "https://a/", "b": "https://b/"},
            default_window="b",
        )
        with patch.object(bot._session, "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            await bot.send_text("hi")
        args, _ = mock_post.call_args
        assert args[0] == "https://b/"

    async def test_image_uses_window_open_id(self) -> None:
        bot = _make_multi_window_bot()
        with patch.object(bot, "_upload_file") as mock_upload:
            with patch.object(bot, "_org_group_send") as mock_send:
                mock_send.return_value = True
                ok = await bot.send_image("media_abc", window="ops")
        assert ok is True
        args = mock_send.call_args[0]
        # open_conversation_id 应该是 ops 对应的 oc_ops
        assert args[0] == "oc_ops"


# ---------------------------------------------------------------------------
# ErpInstance: 真实 ws server 测试
# ---------------------------------------------------------------------------

class _MiniServer:
    """监听本地,接收 ws 消息,允许测试拉取。"""

    def __init__(self) -> None:
        from aiohttp import web
        self.app = web.Application()
        self.app.router.add_get("/ws", self._handle)
        self.received: list[dict[str, Any]] = []
        self._runner: Any = None
        self._site: Any = None

    async def _handle(self, request: Any) -> Any:
        from aiohttp import web
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == 1:  # TEXT
                try:
                    self.received.append(json.loads(msg.data))
                except Exception:
                    pass
        return ws

    async def start(self, port: int = 0) -> int:
        from aiohttp import web
        self._runner = web.AppRunner(self.app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, "127.0.0.1", port)
        await self._site.start()
        # 端口探测
        sockets = list(self._runner.sites)[0]._server.sockets
        return sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._site is not None:
            await self._site.stop()
        if self._runner is not None:
            await self._runner.cleanup()


@pytest.mark.skipif(
    not pytest.importorskip("aiohttp", reason="aiohttp not installed"),
    reason="aiohttp not installed",
)
class TestErpInstance:
    async def test_send_text(self) -> None:
        srv = _MiniServer()
        port = await srv.start()
        peer = ErpInstance(name="erp_a", ws_url=f"ws://127.0.0.1:{port}/ws")
        await peer.connect()
        try:
            ok = await peer.send_text("hello")
        finally:
            await peer.stop()
            await srv.stop()
        assert ok is True
        assert len(srv.received) == 1
        msg = srv.received[0]
        assert msg["type"] == "erp.reply"
        assert msg["payload"]["content"] == "hello"
        assert msg["payload"]["from"] == "erp_a"

    async def test_at_ignored_at_erp_layer(self) -> None:
        """Peer 签名接受 at,但 ErpInstance 实现忽略它(ErrpTarget 会在 Sender 层抛)。"""
        srv = _MiniServer()
        port = await srv.start()
        peer = ErpInstance(name="erp_a", ws_url=f"ws://127.0.0.1:{port}/ws")
        await peer.connect()
        try:
            # ErpInstance 层不拒绝,但内容不带 @
            ok = await peer.send_text("hi", at=["13800000000"])
        finally:
            await peer.stop()
            await srv.stop()
        assert ok is True
        assert srv.received[0]["payload"]["content"] == "hi"

    async def test_stop_unconnected(self) -> None:
        peer = ErpInstance(name="erp_a", ws_url="ws://127.0.0.1:1/")
        await peer.stop()  # 不应抛

    async def test_message_type_override(self) -> None:
        """P0-2 验证:send_text(message_type=...) 必须覆盖 default_message_type。"""
        srv = _MiniServer()
        port = await srv.start()
        peer = ErpInstance(
            name="erp_a",
            ws_url=f"ws://127.0.0.1:{port}/ws",
            default_message_type="erp.reply",
        )
        await peer.connect()
        try:
            ok = await peer.send_text("hi", message_type="erp.order_status_reply")
        finally:
            await peer.stop()
            await srv.stop()
        assert ok is True
        assert len(srv.received) == 1
        msg = srv.received[0]
        # 上层显式传 message_type 优先于 default
        assert msg["type"] == "erp.order_status_reply"
        assert msg["payload"]["message_type"] == "erp.order_status_reply"

    async def test_default_message_type_used_when_unspecified(self) -> None:
        srv = _MiniServer()
        port = await srv.start()
        peer = ErpInstance(
            name="erp_a",
            ws_url=f"ws://127.0.0.1:{port}/ws",
            default_message_type="erp.custom",
        )
        await peer.connect()
        try:
            ok = await peer.send_text("hi")
        finally:
            await peer.stop()
            await srv.stop()
        assert ok is True
        assert srv.received[0]["type"] == "erp.custom"