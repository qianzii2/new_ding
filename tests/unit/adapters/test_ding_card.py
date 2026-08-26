# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""send_ding / send_card / _upload_file 专项测试."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests

from adapters.messaging.dingtalk_bot import BotInstance
from adapters.messaging.dingtalk_token import DingtalkToken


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
    mock = MagicMock(spec=DingtalkToken, access_token="fake-token")
    bot._token = mock
    return mock


class TestSendDing:
    """send_ding 强提醒."""

    @pytest.mark.asyncio
    async def test_send_ding_returns_ding_id(self) -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._robot_client, "robot_send_ding_with_options") as mock_send:
            mock_resp = MagicMock()
            mock_resp.body.ding_send_result_id = "ding-001"
            mock_send.return_value = mock_resp

            ding_id = await bot.send_ding(["user1", "user2"], "紧急通知", remind_type=1)
            assert ding_id == "ding-001"
            assert ding_id is not None

    @pytest.mark.asyncio
    async def test_send_ding_no_result_returns_none(self) -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._robot_client, "robot_send_ding_with_options") as mock_send:
            mock_resp = MagicMock()
            mock_resp.body.ding_send_result_id = None
            mock_send.return_value = mock_resp

            ding_id = await bot.send_ding(["user1"], "test")
            assert ding_id is None
            assert ding_id != "ding-001"

    @pytest.mark.asyncio
    async def test_send_ding_rate_limit_returns_none(self) -> None:
        bot = _make_bot(ding_rate_limit=1)
        _mock_token(bot)
        with patch.object(bot._robot_client, "robot_send_ding_with_options") as mock_send:
            mock_resp = MagicMock()
            mock_resp.body.ding_send_result_id = "ding-001"
            mock_send.return_value = mock_resp

            assert await bot.send_ding(["user1"], "test") == "ding-001"
            # 第二次超限返回 None
            result = await bot.send_ding(["user1"], "test")
            assert result is None
            assert result is not True  # 不是 bool

    @pytest.mark.asyncio
    async def test_send_ding_sdk_exception_returns_none(self) -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(bot._robot_client, "robot_send_ding_with_options") as mock_send:
            mock_send.side_effect = Exception("SDK error")
            ding_id = await bot.send_ding(["user1"], "test")
            assert ding_id is None


class TestSendCard:
    """send_card 交互卡片."""

    @pytest.mark.asyncio
    async def test_send_card_returns_instance_id(self) -> None:
        bot = _make_bot(enable_card_update=True)
        _mock_token(bot)
        bot._card_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.body.result.card_instance_id = "card-inst-001"
        bot._card_client.create_and_deliver.return_value = mock_resp

        card_id = await bot.send_card("tpl-001", {"title": "测试"}, callback_type="STREAM", window="cid:cid_aaa")
        assert card_id == "card-inst-001"
        assert card_id is not None
        assert card_id != ""

    @pytest.mark.asyncio
    async def test_send_card_template_name_lookup(self) -> None:
        bot = _make_bot(enable_card_update=True, card_templates={"order_card": "tpl-real-001"})
        _mock_token(bot)
        bot._card_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.body.result.card_instance_id = "card-inst-002"
        bot._card_client.create_and_deliver.return_value = mock_resp

        card_id = await bot.send_card("order_card", {"title": "订单"}, window="cid:cid_aaa")
        assert card_id == "card-inst-002"
        call_args = bot._card_client.create_and_deliver.call_args[0][0]
        assert call_args.card_template_id == "tpl-real-001"
        assert call_args.card_template_id != "order_card"

    @pytest.mark.asyncio
    async def test_send_card_fallback_to_text(self) -> None:
        bot = _make_bot(enable_card_update=True)
        _mock_token(bot)
        bot._card_client = MagicMock()
        bot._card_client.create_and_deliver.side_effect = Exception("SDK error")

        with patch.object(bot, "send_text", return_value=True):
            card_id = await bot.send_card("tpl-001", {"title": "fallback"}, window="group1")
            assert card_id == "tpl-001"
            assert card_id != "card-inst-001"


class TestUploadFile:
    """_upload_file 文件上传."""

    def test_upload_file_returns_media_id(self, tmp_path: Any) -> None:
        bot = _make_bot()
        _mock_token(bot)
        test_file = tmp_path / "test.png"
        test_file.write_bytes(b"fake image data")

        with patch.object(bot._session, "post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.raise_for_status = MagicMock()
            mock_resp.json.return_value = {"media_id": "media-001"}
            mock_post.return_value = mock_resp

            media_id = bot._upload_file(str(test_file), "image")
            assert media_id == "media-001"
            assert media_id is not None
            assert media_id != ""

    def test_upload_file_not_found_returns_none(self) -> None:
        bot = _make_bot()
        _mock_token(bot)
        media_id = bot._upload_file("/nonexistent/file.png", "image")
        assert media_id is None
        assert media_id != "media-001"

    def test_upload_file_request_failure_returns_none(self, tmp_path: Any) -> None:
        bot = _make_bot()
        _mock_token(bot)
        test_file = tmp_path / "test.png"
        test_file.write_bytes(b"fake")

        with patch.object(bot._session, "post") as mock_post:
            mock_post.side_effect = requests.RequestException("network error")
            media_id = bot._upload_file(str(test_file), "image")
            assert media_id is None

    def test_upload_file_no_media_id_returns_none(self, tmp_path: Any) -> None:
        bot = _make_bot()
        _mock_token(bot)
        test_file = tmp_path / "test.png"
        test_file.write_bytes(b"fake")

        with patch.object(bot._session, "post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.raise_for_status = MagicMock()
            mock_resp.json.return_value = {}
            mock_post.return_value = mock_resp

            media_id = bot._upload_file(str(test_file), "image")
            assert media_id is None