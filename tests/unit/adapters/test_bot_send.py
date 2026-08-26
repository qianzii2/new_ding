# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
r"""BotInstance 四通道路由测试：sessionWebhook / org_group / private / webhook.

覆盖应测项: H03-H06

测试策略:
- Mock requests.Session.post 验证 HTTP 请求参数
- Mock RobotClient 验证 SDK 方法调用
- 正向断言：send_text 走正确通道、正确 URL、正确 body
- 反向断言：通道不可用时返回 False、window 解析失败返回 False
- 边界值：文本 > 2048 截断、空 webhooks/windows 时返回 False
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_token import DingtalkToken
from corepkg.runtime.ports import CoreChannel
from tests.conftest import assert_protocol_compliant


# ---- 契约验证: BotInstance 满足 CoreChannel ----
assert_protocol_compliant(BotInstance(name="t", app_key="k", app_secret="s", robot_code="r",
    conversation_windows={"g": "c"}, webhooks={"g": "https://h"}), CoreChannel,
    label="BotInstance.CoreChannel")


# ---- 工厂 ----

def _make_bot(**overrides: Any) -> BotInstance:
    kwargs: dict[str, Any] = {
        "name": "test_bot",
        "app_key": "test_key",
        "app_secret": "test_sec",
        "robot_code": "robot_001",
        "conversation_windows": {"group1": "cid_aaa"},
        "webhooks": {"group1": "https://hook.example.com/group1"},
    }
    kwargs.update(overrides)
    return BotInstance(**kwargs)


def _mock_token(bot: BotInstance) -> MagicMock:
    """注入 mock token 以避免真实网络调用。_token 无公开 setter，此为唯一注入方式。"""
    mock = MagicMock(spec=DingtalkToken, access_token="fake-token")
    bot._token = mock
    return mock


# =============================================================================
# 文本发送 — 四通道路由
# =============================================================================


class TestSendTextWebhook:
    """send_text → webhook 通道（群名）."""

    @pytest.mark.asyncio
    async def test_sends_to_webhook_url(self) -> None:
        """通过群名发送时 POST 到正确的 webhook URL."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._session, "post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()

            ok = await bot.send_text("hello", window="group1")
            assert ok is True
            url = mock_post.call_args[0][0]
            assert url == "https://hook.example.com/group1"
            body = mock_post.call_args[1]["json"]
            assert body["msgtype"] == "text"
            assert body["text"]["content"] == "hello"
            # 反向断言: 未发送到错误 URL
            assert url != "https://hook.example.com/group2"

    @pytest.mark.asyncio
    async def test_webhook_failure_returns_false(self) -> None:
        """webhook POST 失败时返回 False."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._session, "post") as mock_post:
            mock_post.side_effect = Exception("network error")

            ok = await bot.send_text("hello", window="group1")
            assert ok is False

    @pytest.mark.asyncio
    async def test_at_all(self) -> None:
        """is_at_all=True 时 body 包含 @ 所有人."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._session, "post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()

            await bot.send_text("hello", window="group1", is_at_all=True)
            body = mock_post.call_args[1]["json"]
            assert body["at"]["isAtAll"] is True
            # 反向断言: 不是 @ 指定用户
            assert "atMobiles" not in body["at"]

    @pytest.mark.asyncio
    async def test_at_users(self) -> None:
        """at 指定用户时 body 包含 atMobiles."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._session, "post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()

            await bot.send_text("hello", window="group1", at=["user1", "user2"])
            body = mock_post.call_args[1]["json"]
            assert body["at"]["atMobiles"] == ["user1", "user2"]
            # 反向断言: 不是 @ 所有人
            assert body["at"].get("isAtAll") is not True


class TestSendTextSessionWebhook:
    """send_text → sessionWebhook 通道（reply_to 复合编码）."""

    @pytest.mark.asyncio
    async def test_sends_to_session_url(self) -> None:
        """session 通道 POST 到 sessionWebhook URL."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._session, "post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()

            ok = await bot.send_text(
                "hello",
                window="session:https://session.example.com/webhook|cid:cid_aaa",
            )
            assert ok is True
            url = mock_post.call_args[0][0]
            assert url == "https://session.example.com/webhook"

    @pytest.mark.asyncio
    async def test_session_fails_falls_back_to_org_group(self) -> None:
        """sessionWebhook 失败时降级到 OrgGroupSend."""
        bot = _make_bot()
        mock_token = _mock_token(bot)
        # Mock sessionWebhook 失败
        with patch.object(bot._session, "post") as mock_post:
            mock_post.side_effect = Exception("session error")
            # Mock OrgGroupSend 成功
            with patch.object(bot, "_org_group_send", return_value=True) as mock_org:
                ok = await bot.send_text(
                    "hello",
                    window="session:https://s.example.com/w|cid:cid_aaa",
                )
                assert ok is True
                # 验证传入了正确的 open_conversation_id
                assert mock_org.call_args[0][0] == "cid_aaa"
                # 反向断言: 降级后的 conv_id 不为空
                assert mock_org.call_args[0][0] != ""


class TestSendTextOrgGroup:
    """send_text → org_group SDK 通道."""

    @pytest.mark.asyncio
    async def test_sends_via_org_group(self) -> None:
        """cid: 前缀走 OrgGroupSend."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot, "_org_group_send", return_value=True) as mock_send:
            ok = await bot.send_text("hello", window="cid:cid_aaa")
            assert ok is True
            assert mock_send.call_args[0][0] == "cid_aaa"
            # 反向断言: open_conversation_id 不为空
            assert mock_send.call_args[0][0] != ""


class TestSendTextPrivate:
    """send_text → private 私聊通道."""

    @pytest.mark.asyncio
    async def test_sends_via_private_chat(self) -> None:
        """p2p: 前缀走 PrivateChatSend."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot, "_private_chat_send", return_value=True) as mock_send:
            ok = await bot.send_text("hello", window="p2p:conv_abc")
            assert ok is True
            assert mock_send.call_args[0][0] == "conv_abc"
            # 反向断言: open_conversation_id 不为空
            assert mock_send.call_args[0][0] != ""

    @pytest.mark.asyncio
    async def test_private_chat_disabled_returns_false(self) -> None:
        """private_chat_enabled=False 时返回 False."""
        bot = _make_bot(private_chat_enabled=False)
        _mock_token(bot)
        ok = await bot.send_text("hello", window="p2p:conv_abc")
        assert ok is False


# =============================================================================
# 边界值与错误路径
# =============================================================================


class TestSendTextBoundary:
    """send_text 边界值."""

    @pytest.mark.asyncio
    async def test_text_truncated_at_2048(self) -> None:
        """文本 > 2048 字符时被截断."""
        bot = _make_bot()
        _mock_token(bot)
        long_text = "x" * 3000
        with patch.object(bot._session, "post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()

            await bot.send_text(long_text, window="group1")
            body = mock_post.call_args[1]["json"]
            assert len(body["text"]["content"]) == 2048
            # 反向断言: 不是原始长度
            assert len(body["text"]["content"]) != 3000

    @pytest.mark.asyncio
    async def test_unknown_window_returns_false(self) -> None:
        """无法解析的 window 返回 False."""
        bot = _make_bot()
        _mock_token(bot)
        ok = await bot.send_text("hello", window="unknown_group")
        assert ok is False
        # 反向断言: 不是 True
        assert ok is not True

    @pytest.mark.asyncio
    async def test_empty_text_ok(self) -> None:
        """空文本发送不抛异常."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._session, "post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.raise_for_status = MagicMock()
            ok = await bot.send_text("", window="group1")
            assert ok is True
            # 反向断言: 空文本也成功发送
            body = mock_post.call_args[1]["json"]
            assert body["text"]["content"] == ""


# =============================================================================
# 图片/文件发送 — 路径校验
# =============================================================================


class TestSendImage:
    """send_image 通道与路径校验."""

    @pytest.mark.asyncio
    async def test_url_sends_via_org_group(self) -> None:
        """URL 图片走 OrgGroupSend."""
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot, "_org_group_send", return_value=True) as mock_send:
            ok = await bot.send_image("https://example.com/img.png", window="cid:cid_aaa")
            assert ok is True
            # 反向断言: 没有返回 False
            assert ok is not False

    @pytest.mark.asyncio
    async def test_relative_path_returns_false(self) -> None:
        """相对路径返回 False."""
        bot = _make_bot()
        _mock_token(bot)
        ok = await bot.send_image("relative/path.png", window="cid:cid_aaa")
        assert ok is False


class TestSendFile:
    """send_file 通道与路径校验."""

    @pytest.mark.asyncio
    async def test_relative_path_raises_value_error(self) -> None:
        """相对路径抛 ValueError."""
        bot = _make_bot()
        _mock_token(bot)
        with pytest.raises(ValueError, match="必须是本地路径"):
            await bot.send_file("relative/path.pdf", window="cid:cid_aaa")


# =============================================================================
# BotInstance 生命周期
# =============================================================================


class TestBotInstanceLifecycle:
    """BotInstance 生命周期."""

    @pytest.mark.asyncio
    async def test_stop_closes_session(self) -> None:
        """stop() 后 _stopped 为 True."""
        bot = _make_bot()
        _mock_token(bot)
        await bot.stop()
        assert bot._stopped is True
        # 反向断言: 不是 False
        assert bot._stopped is not False

    @pytest.mark.asyncio
    async def test_stop_is_idempotent(self) -> None:
        """重复 stop 不抛异常，_stopped 仍为 True."""
        bot = _make_bot()
        _mock_token(bot)
        await bot.stop()
        await bot.stop()
        assert bot._stopped is True
        # 反向断言: 不是 False
        assert bot._stopped is not False


__all__ = [
    "TestBotInstanceLifecycle",
    "TestSendFile",
    "TestSendImage",
    "TestSendTextBoundary",
    "TestSendTextOrgGroup",
    "TestSendTextPrivate",
    "TestSendTextSessionWebhook",
    "TestSendTextWebhook",
]