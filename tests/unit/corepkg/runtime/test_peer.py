# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Peer 层测试。BotInstance 走 mock requests;ErpInstance 走真实 mini ws server."""

from __future__ import annotations

import json
import uuid
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_in,
    expect_is,
    expect_true,
)

_HAS_SDK = (
    __import__("importlib").util.find_spec("alibabacloud_dingtalk") is not None
    and __import__("importlib").util.find_spec("aiohttp") is not None
    and __import__("importlib").util.find_spec("polars") is not None
)

pytestmark = pytest.mark.skipif(
    not _HAS_SDK,
    reason="test_peer 需要 alibabacloud_dingtalk + aiohttp + polars 全部安装;当前缺包",
)

import contextlib

from aiohttp import web

from corepkg.runtime.peer import BotInstance, ErpInstance, PeerRegistry


def _make_bot(name: str = "order_bot") -> BotInstance:
    return BotInstance(
        name=name,
        app_key="key",
        app_secret=uuid.uuid4().hex,
        robot_code="robot_code_123",
        conversation_windows={"default": "open_id_1"},
        webhooks={"default": "https://example.com/hook"},
    )


def _make_multi_window_bot() -> BotInstance:
    """多 window bot.

    webhooks 里两个,SDK channel 两个。

    Returns:
        一个配置好的多窗口 BotInstance。
    """
    return BotInstance(
        name="multi",
        app_key="k",
        app_secret=uuid.uuid4().hex,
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


class _TestPeerRegistry:
    @staticmethod
    def test_register_and_get() -> None:
        reg = PeerRegistry()
        bot = _make_bot()
        reg.register(bot)
        expect_is(reg.get("order_bot"), bot, "注册表应返回同一节点实例")

    @staticmethod
    def test_duplicate_raises() -> None:
        reg = PeerRegistry()
        bot = _make_bot()
        reg.register(bot)
        with pytest.raises(ValueError, match="已注册"):
            reg.register(bot)

    @staticmethod
    def test_missing_raises() -> None:
        reg = PeerRegistry()
        with pytest.raises(KeyError):
            reg.get("missing")


class _TestBotInstanceSendText:
    @staticmethod
    async def test_webhook_called() -> None:
        bot = _make_bot()
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hello", is_at_all=False)
        expect_true(ok, "发送操作应成功")
        mock_post.assert_called_once()
        args, kwargs = mock_post.call_args
        expect_equal(args[0], "https://example.com/hook", 'args[0] == "https://example.com/hook"')
        body = kwargs["json"]
        expect_equal(body["msgtype"], "text", 'body["msgtype"] == "text"')
        expect_equal(body["text"]["content"], "hello", 'body["text"]["content"] == "hello"')

    @staticmethod
    async def test_at_all() -> None:
        bot = _make_bot()
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hi", is_at_all=True)
        expect_true(ok, "发送操作应成功")
        body = mock_post.call_args.kwargs["json"]
        expect_equal(body["at"], {"isAtAll": True}, 'body["at"] == {"isAtAll": True}')

    @staticmethod
    async def test_truncate_long() -> None:
        bot = _make_bot()
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            content = "x" * 3000
            await bot.send_text(content)
        body = mock_post.call_args.kwargs["json"]
        expect_equal(len(body["text"]["content"]), 2048, 'len(body["text"]["content"]) == 2048')

    @staticmethod
    async def test_failure_returns_false() -> None:
        bot = _make_bot()
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            mock_post.side_effect = RuntimeError("net error")
            ok = await bot.send_text("hi")
        expect_false(ok, "发送操作应失败")


class _TestBotInstanceImageFile:
    @staticmethod
    async def test_send_image_url_no_upload() -> None:
        """非本地路径应跳过 upload."""
        bot = _make_bot()
        with (
            patch.object(bot, "_upload_file") as mock_upload,
            patch.object(bot, "_org_group_send") as mock_send,
        ):
            mock_send.return_value = True
            ok = await bot.send_image("media_id_abc")
        expect_true(ok, "发送操作应成功")
        mock_upload.assert_not_called()
        args = mock_send.call_args[0]
        expect_in("photoURL", args[2], '"photoURL" in args[2]')

    @staticmethod
    async def test_send_file_requires_path() -> None:
        bot = _make_bot()
        with pytest.raises(ValueError, match="必须是本地路径"):
            await bot.send_file("not/a/real/path")


class _TestBotInstanceStop:
    @staticmethod
    async def test_stop_is_noop() -> None:
        bot = _make_bot()
        await bot.stop()  # 不应抛


class _TestBotInstanceMultiWindow:
    """验证 BotInstance 必须按 Target.window 选 webhook."""

    @staticmethod
    async def test_default_window_used_when_unspecified() -> None:
        bot = _make_multi_window_bot()
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hi")
        expect_true(ok, "发送操作应成功")
        args, _ = mock_post.call_args
        # 默认走 "default" key 的 webhook
        expect_equal(
            args[0],
            "https://example.com/hook_default",
            'args[0] == "https://example.com/hook_default"',
        )

    @staticmethod
    async def test_explicit_window_routes_correctly() -> None:
        bot = _make_multi_window_bot()
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            ok = await bot.send_text("hi", window="ops")
        expect_true(ok, "发送操作应成功")
        args, _ = mock_post.call_args
        # window="ops" → 对应 webhook
        expect_equal(
            args[0], "https://example.com/hook_ops", 'args[0] == "https://example.com/hook_ops"'
        )

    @staticmethod
    async def test_unknown_window_returns_false() -> None:
        bot = _make_multi_window_bot()
        ok = await bot.send_text("hi", window="nonexistent")
        expect_false(ok, "发送操作应失败")

    @staticmethod
    async def test_default_window_override() -> None:
        """构造时显式 default_window='ops',未指定 window 时走 ops."""
        bot = BotInstance(
            name="x",
            app_key="k",
            app_secret=uuid.uuid4().hex,
            robot_code="r",
            conversation_windows={"a": "oc_a", "b": "oc_b"},
            webhooks={"a": "https://a/", "b": "https://b/"},
            default_window="b",
        )
        with patch.object(vars(bot)["_session"], "post") as mock_post:
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            mock_post.return_value = resp
            await bot.send_text("hi")
        args, _ = mock_post.call_args
        expect_equal(args[0], "https://b/", 'args[0] == "https://b/"')

    @staticmethod
    async def test_image_uses_window_open_id() -> None:
        bot = _make_multi_window_bot()
        with patch.object(bot, "_upload_file"), patch.object(bot, "_org_group_send") as mock_send:
            mock_send.return_value = True
            ok = await bot.send_image("media_abc", window="ops")
        expect_true(ok, "发送操作应成功")
        args = mock_send.call_args[0]
        # open_conversation_id 应该是 ops 对应的 oc_ops
        expect_equal(args[0], "oc_ops", 'args[0] == "oc_ops"')


# ---------------------------------------------------------------------------
# ErpInstance: 真实 ws server 测试
# ---------------------------------------------------------------------------


class _MiniServer:
    """监听本地,接收 ws 消息,允许测试拉取."""

    def __init__(self) -> None:
        self.app = web.Application()
        self.app.router.add_get("/ws", self._handle)
        self.received: list[dict[str, Any]] = []
        self._runner: Any = None
        self._site: Any = None

    async def _handle(self, request: Any) -> Any:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == 1:  # TEXT
                with contextlib.suppress(Exception):
                    self.received.append(json.loads(msg.data))
        return ws

    async def start(self, port: int = 0) -> int:
        self._runner = web.AppRunner(self.app)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, "127.0.0.1", port)
        await self._site.start()
        # aiohttp 在启动后通过公开属性返回动态分配端口。
        return self._site.port

    async def stop(self) -> None:
        if self._site is not None:
            await self._site.stop()
        if self._runner is not None:
            await self._runner.cleanup()


@pytest.mark.skipif(
    not pytest.importorskip("aiohttp", reason="aiohttp not installed"),
    reason="aiohttp not installed",
)
class _TestErpInstance:
    @staticmethod
    async def test_send_text() -> None:
        srv = _MiniServer()
        port = await srv.start()
        peer = ErpInstance(name="erp_a", ws_url=f"ws://127.0.0.1:{port}/ws")
        await peer.connect()
        try:
            ok = await peer.send_text("hello")
        finally:
            await peer.stop()
            await srv.stop()
        expect_true(ok, "发送操作应成功")
        expect_equal(len(srv.received), 1, "len(srv.received) == 1")
        msg = srv.received[0]
        expect_equal(msg["type"], "erp.reply", 'msg["type"] == "erp.reply"')
        expect_equal(msg["payload"]["content"], "hello", 'msg["payload"]["content"] == "hello"')
        expect_equal(msg["payload"]["from"], "erp_a", 'msg["payload"]["from"] == "erp_a"')

    @staticmethod
    async def test_at_ignored_at_erp_layer() -> None:
        """Peer 签名接受 at,但 ErpInstance 实现忽略它(ErrpTarget 会在 Sender 层抛)."""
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
        expect_true(ok, "发送操作应成功")
        expect_equal(
            srv.received[0]["payload"]["content"],
            "hi",
            'srv.received[0]["payload"]["content"] == "hi"',
        )

    @staticmethod
    async def test_stop_unconnected() -> None:
        peer = ErpInstance(name="erp_a", ws_url="ws://127.0.0.1:1/")
        await peer.stop()  # 不应抛

    @staticmethod
    async def test_message_type_override() -> None:
        """验证 send_text(message_type=...) 必须覆盖 default_message_type."""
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
        expect_true(ok, "发送操作应成功")
        expect_equal(len(srv.received), 1, "len(srv.received) == 1")
        msg = srv.received[0]
        # 上层显式传 message_type 优先于 default
        expect_equal(
            msg["type"], "erp.order_status_reply", 'msg["type"] == "erp.order_status_reply"'
        )
        expect_equal(
            msg["payload"]["message_type"],
            "erp.order_status_reply",
            'msg["payload"]["message_type"] == "erp.order_status_reply"',
        )

    @staticmethod
    async def test_default_message_type_used_when_unspecified() -> None:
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
        expect_true(ok, "发送操作应成功")
        expect_equal(
            srv.received[0]["type"], "erp.custom", 'srv.received[0]["type"] == "erp.custom"'
        )


TestBotInstanceImageFile = _TestBotInstanceImageFile
TestBotInstanceMultiWindow = _TestBotInstanceMultiWindow
TestBotInstanceSendText = _TestBotInstanceSendText
TestBotInstanceStop = _TestBotInstanceStop
TestErpInstance = _TestErpInstance
TestPeerRegistry = _TestPeerRegistry
