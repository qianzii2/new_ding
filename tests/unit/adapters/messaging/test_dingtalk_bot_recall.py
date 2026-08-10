# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""BotInstance 新功能测试: 撤回消息、卡片更新/关闭、文件下载、钉提醒撤回."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from adapters.messaging.dingtalk_bot import BotInstance as _BotInstance


def _make_bot() -> _BotInstance:
    """构造一个最小可用的 _BotInstance (跳过 OAuth/Robot SDK 真实握手)."""
    return _BotInstance(
        name="bot1",
        app_key="test_app_key",
        app_secret=_BotInstance._TEST_APP_SECRET,
        robot_code="RBT_CODE",
        conversation_windows={"default": "open_id_1"},
        webhooks={"default": "https://example.com/webhook"},
    )


def _mock_token(bot: _BotInstance) -> None:
    """Mock bot._token.access_token,避免实际网络请求."""
    bot._token = MagicMock()
    bot._token.access_token = "fake_access_token"
    bot._token._sdk_config = MagicMock()


class _TestRecallMessage:
    """撤回消息功能测试."""

    @staticmethod
    def test_recall_group_message_success() -> None:
        """群聊消息撤回成功."""
        bot = _make_bot()
        _mock_token(bot)

        with patch.object(
            bot._robot_client, "org_group_recall_with_options", return_value=MagicMock()
        ) as mock_recall:
            result = bot._org_group_recall("msg_123", "open_id_1")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "群聊撤回应成功")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock_recall.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    def test_recall_group_message_failure() -> None:
        """群聊消息撤回失败返回 False."""
        bot = _make_bot()
        _mock_token(bot)

        with patch.object(
            bot._robot_client,
            "org_group_recall_with_options",
            side_effect=Exception("test error"),
        ):
            from tests.unit.adapters.asserts import expect_false
            result = bot._org_group_recall("msg_123", "open_id_1")
            expect_false(result, "失败时应返回 False")

    @staticmethod
    def test_recall_private_message_success() -> None:
        """私聊消息撤回成功."""
        bot = _make_bot()
        _mock_token(bot)

        with patch.object(
            bot._robot_client, "batch_recall_private_chat_with_options", return_value=MagicMock()
        ) as mock_recall:
            result = bot._private_chat_recall("msg_456", "oc_abc123")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "私聊撤回应成功")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock_recall.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_message_async_with_window() -> None:
        """通过 recall_message 接口撤回."""
        bot = _make_bot()
        _mock_token(bot)

        with patch.object(bot, "_org_group_recall", return_value=True) as mock:
            result = await bot.recall_message(
                "msg_789", msg_type="sampleText", window="default"
            )

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "通过 recall_message 撤回应成功")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock.call_count, 1, "应调用内部方法")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_message_invalid_window() -> None:
        """无效 window 返回 False."""
        bot = _make_bot()
        _mock_token(bot)

        result = await bot.recall_message("msg_000", window="nonexistent")

        from tests.unit.adapters.asserts import expect_false
        expect_false(result, "无效 window 应返回 False")


class _TestCardUpdate:
    """卡片更新功能测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_update_card_success() -> None:
        """卡片更新成功."""
        bot = _make_bot()
        _mock_token(bot)
        # 模拟 card_client
        mock_card_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_card_client.update_card.return_value = mock_resp
        bot._card_client = mock_card_client

        result = await bot.update_card(
            "card_123", card_data={"title": "新标题", "content": "新内容"}
        )

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "卡片更新应成功")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock_card_client.update_card.call_count, 1, "应调用 1 次 SDK")


class _TestCloseCard:
    """卡片关闭功能测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_close_card_success() -> None:
        """卡片关闭成功."""
        bot = _make_bot()
        _mock_token(bot)
        # 模拟 card_client
        mock_card_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_card_client.close_top_card.return_value = mock_resp
        bot._card_client = mock_card_client

        result = await bot.close_card("card_456")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "卡片关闭应成功")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock_card_client.close_top_card.call_count, 1, "应调用 1 次 SDK")


class _TestRecallDing:
    """钉提醒撤回功能测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_ding_success() -> None:
        """钉提醒撤回成功."""
        bot = _make_bot()
        _mock_token(bot)

        with patch.object(
            bot._robot_client, "robot_recall_ding_with_options", return_value=MagicMock()
        ) as mock:
            result = await bot.recall_ding("ding_789")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "钉撤回应成功")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_ding_failure() -> None:
        """钉提醒撤回失败返回 False."""
        bot = _make_bot()
        _mock_token(bot)

        with patch.object(
            bot._robot_client,
            "robot_recall_ding_with_options",
            side_effect=Exception("test error"),
        ):
            from tests.unit.adapters.asserts import expect_false
            result = await bot.recall_ding("ding_err")
            expect_false(result, "失败时应返回 False")


class _TestQueryPrivateChat:
    """私聊消息查询功能测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_private_chat_success() -> None:
        """私聊消息查询成功."""
        bot = _make_bot()
        _mock_token(bot)

        mock_resp = MagicMock()
        mock_resp.body.has_more = False
        mock_resp.body.next_cursor = 0
        mock_resp.body.list = [{"msgId": "m1", "text": "hello"}]
        with patch.object(
            bot._robot_client, "private_chat_query_with_options", return_value=mock_resp
        ):
            result = await bot.query_private_chat("oc_abc")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result is not None, "查询应返回非空")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(len(result["messages"]), 1, "应有 1 条消息")


class _TestDownloadFile:
    """文件下载功能测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_download_file_success() -> None:
        """文件下载成功."""
        bot = _make_bot()
        _mock_token(bot)

        mock_resp = MagicMock()
        mock_resp.body.data = b"file_content_bytes"
        with patch.object(
            bot._robot_client, "robot_message_file_download_with_options", return_value=mock_resp
        ) as mock:
            result = await bot.download_file("msg_123")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result == b"file_content_bytes", "应返回文件内容")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_download_file_with_save(tmp_path) -> None:
        """文件下载并保存到本地."""
        bot = _make_bot()
        _mock_token(bot)

        mock_resp = MagicMock()
        mock_resp.body.data = b"hello_world"
        save_path = str(tmp_path / "downloaded.txt")

        with patch.object(
            bot._robot_client, "robot_message_file_download_with_options", return_value=mock_resp
        ):
            result = await bot.download_file("msg_456", save_path=save_path)

        from tests.unit.adapters.asserts import expect_true
        expect_true(result == b"hello_world", "应返回文件内容")
        # 验证文件已保存
        import pathlib
        expect_true(pathlib.Path(save_path).exists(), "文件应保存到本地")
        expect_true(
            pathlib.Path(save_path).read_bytes() == b"hello_world",
            "文件内容应正确",
        )


TestRecallMessage = _TestRecallMessage
TestCardUpdate = _TestCardUpdate
TestCloseCard = _TestCloseCard
TestRecallDing = _TestRecallDing
TestQueryPrivateChat = _TestQueryPrivateChat
TestDownloadFile = _TestDownloadFile


__all__ = [
    "TestRecallMessage",
    "TestCardUpdate",
    "TestCloseCard",
    "TestRecallDing",
    "TestQueryPrivateChat",
    "TestDownloadFile",
]
