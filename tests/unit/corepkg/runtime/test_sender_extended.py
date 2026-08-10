# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender 端到端测试: 验证新 Intent 通过 _dispatch_intent 正确分派到 Peer."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    add_robot_to_group,
    batch_recall_group,
    batch_recall_oto,
    batch_send_oto,
    clear_robot_plugin,
    create_and_deliver_card,
    execute_ai_skill,
    get_bot_list_in_group,
    get_card_template,
    list_card_templates,
    manage_single_chat_status,
    query_bot_instance_in_group,
    query_ding_read_status,
    query_robot_plugin,
    recall_ding,
    recall_emotion,
    recall_message,
    register_card_callback,
    reply_emotion,
    send_ding_message,
    set_robot_plugin,
    streaming_update_card,
    update_card,
    close_card,
    download_file,
)
from corepkg.runtime.sender import _dispatch_intent

# _do_xxx 实装在 _intent_handlers, 测试直接从此导入
from corepkg.runtime import _intent_handlers as _handlers

# 绑定到局部名, 与测试中的函数名一致
_do_add_robot_to_group = _handlers._do_add_robot_to_group
_do_batch_recall_group = _handlers._do_batch_recall_group
_do_batch_recall_oto = _handlers._do_batch_recall_oto
_do_batch_send_oto = _handlers._do_batch_send_oto
_do_clear_robot_plugin = _handlers._do_clear_robot_plugin
_do_close_card = _handlers._do_close_card
_do_create_and_deliver_card = _handlers._do_create_and_deliver_card
_do_download_file = _handlers._do_download_file
_do_execute_ai_skill = _handlers._do_execute_ai_skill
_do_get_bot_list_in_group = _handlers._do_get_bot_list_in_group
_do_get_card_template = _handlers._do_get_card_template
_do_list_card_templates = _handlers._do_list_card_templates
_do_manage_single_chat_status = _handlers._do_manage_single_chat_status
_do_query_bot_instance_in_group = _handlers._do_query_bot_instance_in_group
_do_query_ding_read_status = _handlers._do_query_ding_read_status
_do_query_robot_plugin = _handlers._do_query_robot_plugin
_do_recall_ding = _handlers._do_recall_ding
_do_recall_emotion = _handlers._do_recall_emotion
_do_recall_message = _handlers._do_recall_message
_do_register_card_callback = _handlers._do_register_card_callback
_do_reply_emotion = _handlers._do_reply_emotion
_do_send_card = _handlers._do_send_card
_do_send_ding = _handlers._do_send_ding
_do_send_ding_message = _handlers._do_send_ding_message
_do_send_file = _handlers._do_send_file
_do_send_image = _handlers._do_send_image
_do_send_text = _handlers._do_send_text
_do_set_robot_plugin = _handlers._do_set_robot_plugin
_do_streaming_update_card = _handlers._do_streaming_update_card
_do_update_card = _handlers._do_update_card


def _make_peer() -> Any:
    """构造 mock peer; 所有方法都是 AsyncMock 默认返回 True."""
    peer = MagicMock()
    peer.recall_message = AsyncMock(return_value=True)
    peer.update_card = AsyncMock(return_value=True)
    peer.close_card = AsyncMock(return_value=True)
    peer.download_file = AsyncMock(return_value=b"data")
    peer.recall_ding = AsyncMock(return_value=True)
    peer.batch_send_oto = AsyncMock(return_value=True)
    peer.batch_recall_group = AsyncMock(return_value=True)
    peer.batch_recall_oto = AsyncMock(return_value=True)
    peer.reply_emotion = AsyncMock(return_value=True)
    peer.recall_emotion = AsyncMock(return_value=True)
    peer.execute_ai_skill = AsyncMock(return_value={"output": "ok"})
    peer.set_robot_plugin = AsyncMock(return_value=True)
    peer.query_robot_plugin = AsyncMock(return_value=[{"id": "p1"}])
    peer.clear_robot_plugin = AsyncMock(return_value=True)
    peer.add_robot_to_group = AsyncMock(return_value=True)
    peer.get_bot_list_in_group = AsyncMock(return_value=[{"bot_id": "b1"}])
    peer.query_bot_instance_in_group = AsyncMock(return_value={"list": [], "has_more": False})
    peer.manage_single_chat_status = AsyncMock(return_value=True)
    peer.send_ding_message = AsyncMock(return_value=True)
    peer.query_ding_read_status = AsyncMock(return_value={"read_count": 0})
    peer.streaming_update_card = AsyncMock(return_value=True)
    peer.register_card_callback = AsyncMock(return_value=True)
    peer.create_and_deliver_card = AsyncMock(return_value="track_1")
    peer.list_card_templates = AsyncMock(return_value=[{"id": "t1"}])
    peer.get_card_template = AsyncMock(return_value={"id": "t1"})
    return peer


def _target() -> Target:
    return Target(kind="bot", name="bot1", window="default")


class _TestDispatchBasics:
    """基础 Intent 分发测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_message() -> None:
        peer = _make_peer()
        intent = recall_message("msg_1")
        result = await _do_recall_message(peer, intent, _target())
        from tests.unit.corepkg._asserts import expect_true
        expect_true(result, "dispatch 返回 True")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.recall_message.call_count, 1, "应调用 peer.recall_message")

    @staticmethod
    @pytest.mark.asyncio
    async def test_update_card() -> None:
        peer = _make_peer()
        intent = update_card("card_1", {"k": "v"})
        await _do_update_card(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.update_card.call_count, 1, "应调用 peer.update_card")

    @staticmethod
    @pytest.mark.asyncio
    async def test_close_card() -> None:
        peer = _make_peer()
        intent = close_card("card_1")
        await _do_close_card(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.close_card.call_count, 1, "应调用 peer.close_card")

    @staticmethod
    @pytest.mark.asyncio
    async def test_download_file() -> None:
        peer = _make_peer()
        intent = download_file("msg_1")
        result = await _do_download_file(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(result, b"data", "下载应返回 bytes")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_ding() -> None:
        peer = _make_peer()
        intent = recall_ding("ding_1")
        await _do_recall_ding(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.recall_ding.call_count, 1, "应调用 peer.recall_ding")


class _TestDispatchExtended:
    """扩展 Intent 分发测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_send_oto() -> None:
        peer = _make_peer()
        intent = batch_send_oto(["u1"], "K", "P")
        await _do_batch_send_oto(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.batch_send_oto.call_count, 1, "应调用 peer.batch_send_oto")

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_group() -> None:
        peer = _make_peer()
        intent = batch_recall_group("oc_x", ["p1"])
        await _do_batch_recall_group(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.batch_recall_group.call_count, 1, "应调用 peer.batch_recall_group")

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_oto() -> None:
        peer = _make_peer()
        intent = batch_recall_oto(["p1"])
        await _do_batch_recall_oto(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.batch_recall_oto.call_count, 1, "应调用 peer.batch_recall_oto")

    @staticmethod
    @pytest.mark.asyncio
    async def test_reply_emotion() -> None:
        peer = _make_peer()
        intent = reply_emotion("msg_1", "oc_1", "emoji", emotion_name="smile")
        await _do_reply_emotion(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.reply_emotion.call_count, 1, "应调用 peer.reply_emotion")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_emotion() -> None:
        peer = _make_peer()
        intent = recall_emotion("msg_1", "oc_1", "emoji", emotion_name="smile")
        await _do_recall_emotion(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.recall_emotion.call_count, 1, "应调用 peer.recall_emotion")

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_ai_skill() -> None:
        peer = _make_peer()
        intent = execute_ai_skill("translate", {"text": "hi"})
        await _do_execute_ai_skill(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.execute_ai_skill.call_count, 1, "应调用 peer.execute_ai_skill")

    @staticmethod
    @pytest.mark.asyncio
    async def test_set_robot_plugin() -> None:
        peer = _make_peer()
        intent = set_robot_plugin([{"id": "p1"}])
        await _do_set_robot_plugin(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.set_robot_plugin.call_count, 1, "应调用 peer.set_robot_plugin")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_robot_plugin() -> None:
        peer = _make_peer()
        await _do_query_robot_plugin(peer)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.query_robot_plugin.call_count, 1, "应调用 peer.query_robot_plugin")

    @staticmethod
    @pytest.mark.asyncio
    async def test_clear_robot_plugin() -> None:
        peer = _make_peer()
        await _do_clear_robot_plugin(peer)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.clear_robot_plugin.call_count, 1, "应调用 peer.clear_robot_plugin")

    @staticmethod
    @pytest.mark.asyncio
    async def test_add_robot_to_group() -> None:
        peer = _make_peer()
        intent = add_robot_to_group("oc_xyz")
        await _do_add_robot_to_group(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.add_robot_to_group.call_count, 1, "应调用 peer.add_robot_to_group")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_bot_list_in_group() -> None:
        peer = _make_peer()
        intent = get_bot_list_in_group("oc_xyz")
        await _do_get_bot_list_in_group(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.get_bot_list_in_group.call_count, 1, "应调用 peer.get_bot_list_in_group")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_bot_instance_in_group() -> None:
        peer = _make_peer()
        intent = query_bot_instance_in_group(page_number=2, page_size=50)
        await _do_query_bot_instance_in_group(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.query_bot_instance_in_group.call_count, 1, "应调用 peer.query_bot_instance_in_group")

    @staticmethod
    @pytest.mark.asyncio
    async def test_manage_single_chat_status() -> None:
        peer = _make_peer()
        intent = manage_single_chat_status("ENABLE")
        await _do_manage_single_chat_status(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.manage_single_chat_status.call_count, 1, "应调用 peer.manage_single_chat_status")

    @staticmethod
    @pytest.mark.asyncio
    async def test_send_ding_message() -> None:
        peer = _make_peer()
        intent = send_ding_message("tpl_1", ["u1"])
        await _do_send_ding_message(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.send_ding_message.call_count, 1, "应调用 peer.send_ding_message")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_ding_read_status() -> None:
        peer = _make_peer()
        intent = query_ding_read_status("ding_1")
        await _do_query_ding_read_status(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.query_ding_read_status.call_count, 1, "应调用 peer.query_ding_read_status")

    @staticmethod
    @pytest.mark.asyncio
    async def test_streaming_update_card() -> None:
        peer = _make_peer()
        intent = streaming_update_card("track_1", "content")
        await _do_streaming_update_card(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.streaming_update_card.call_count, 1, "应调用 peer.streaming_update_card")

    @staticmethod
    @pytest.mark.asyncio
    async def test_register_card_callback() -> None:
        peer = _make_peer()
        intent = register_card_callback("url", "route")
        await _do_register_card_callback(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.register_card_callback.call_count, 1, "应调用 peer.register_card_callback")

    @staticmethod
    @pytest.mark.asyncio
    async def test_create_and_deliver_card() -> None:
        peer = _make_peer()
        intent = create_and_deliver_card("tpl_1", {"k": "v"})
        await _do_create_and_deliver_card(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.create_and_deliver_card.call_count, 1, "应调用 peer.create_and_deliver_card")

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_card_templates() -> None:
        peer = _make_peer()
        intent = list_card_templates(["t1"])
        await _do_list_card_templates(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.list_card_templates.call_count, 1, "应调用 peer.list_card_templates")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_card_template() -> None:
        peer = _make_peer()
        intent = get_card_template("t1")
        await _do_get_card_template(peer, intent)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(peer.get_card_template.call_count, 1, "应调用 peer.get_card_template")


TestDispatchBasics = _TestDispatchBasics
TestDispatchExtended = _TestDispatchExtended


__all__ = ["TestDispatchBasics", "TestDispatchExtended"]
