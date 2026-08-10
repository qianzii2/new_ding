# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ErpInstance 扩展桩方法测试: 所有 ERP 不支持的功能应返回 False/None."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from adapters.messaging.erp_ws import _ErpInstance


def _make_erp() -> _ErpInstance:
    return _ErpInstance(
        name="erp1",
        ws_url="ws://example.com:8765",
    )


class _TestErpBatchRecall:
    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_group() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.batch_recall_group("oc_xyz", ["p1"])
        expect_false(result, "ERP batch_recall_group 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_oto() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.batch_recall_oto(["p1"])
        expect_false(result, "ERP batch_recall_oto 应返回 False")


class _TestErpBatchSendOTO:
    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_send_oto() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.batch_send_oto(["u1"], "K", "P")
        expect_false(result, "ERP batch_send_oto 应返回 False")


class _TestErpEmotion:
    @staticmethod
    @pytest.mark.asyncio
    async def test_reply_emotion() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.reply_emotion("msg", "oc", "emoji", "smile")
        expect_false(result, "ERP reply_emotion 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_emotion() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.recall_emotion("msg", "oc", "emoji", "smile")
        expect_false(result, "ERP recall_emotion 应返回 False")


class _TestErpAiSkill:
    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_ai_skill() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.execute_ai_skill("skill_1")
        expect_equal(result, None, "ERP execute_ai_skill 应返回 None")


class _TestErpPlugin:
    @staticmethod
    @pytest.mark.asyncio
    async def test_set_plugin() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.set_robot_plugin([{"p": "1"}])
        expect_false(result, "ERP set_robot_plugin 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_plugin() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.query_robot_plugin()
        expect_equal(result, None, "ERP query_robot_plugin 应返回 None")

    @staticmethod
    @pytest.mark.asyncio
    async def test_clear_plugin() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.clear_robot_plugin()
        expect_false(result, "ERP clear_robot_plugin 应返回 False")


class _TestErpGroupMgmt:
    @staticmethod
    @pytest.mark.asyncio
    async def test_add_robot_to_group() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.add_robot_to_group("oc_xyz")
        expect_false(result, "ERP add_robot_to_group 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_bot_list() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.get_bot_list_in_group("oc_xyz")
        expect_equal(result, None, "ERP get_bot_list_in_group 应返回 None")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_bot_instance() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.query_bot_instance_in_group()
        expect_equal(result, None, "ERP query_bot_instance_in_group 应返回 None")

    @staticmethod
    @pytest.mark.asyncio
    async def test_manage_single_chat_status() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.manage_single_chat_status("ENABLE")
        expect_false(result, "ERP manage_single_chat_status 应返回 False")


class _TestErpDingMessage:
    @staticmethod
    @pytest.mark.asyncio
    async def test_send_ding_message() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.send_ding_message("tpl_1", ["u1"])
        expect_false(result, "ERP send_ding_message 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_ding_read_status() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.query_ding_read_status("ding_1")
        expect_equal(result, None, "ERP query_ding_read_status 应返回 None")


class _TestErpCardAdvanced:
    @staticmethod
    @pytest.mark.asyncio
    async def test_streaming_update_card() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.streaming_update_card("track_1", "content")
        expect_false(result, "ERP streaming_update_card 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_register_card_callback() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.register_card_callback("url", "route")
        expect_false(result, "ERP register_card_callback 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_create_and_deliver_card() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.create_and_deliver_card("tpl_1", {})
        expect_equal(result, None, "ERP create_and_deliver_card 应返回 None")

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_card_templates() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.list_card_templates()
        expect_equal(result, None, "ERP list_card_templates 应返回 None")

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_card_template() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.get_card_template("t1")
        expect_equal(result, None, "ERP get_card_template 应返回 None")


class _TestErpRecallDing:
    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_ding() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.recall_ding("ding_1")
        expect_false(result, "ERP recall_ding 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_message() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.recall_message("msg_1")
        expect_false(result, "ERP recall_message 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_update_card() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.update_card("card_1", {})
        expect_false(result, "ERP update_card 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_close_card() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_false
        result = await erp.close_card("card_1")
        expect_false(result, "ERP close_card 应返回 False")

    @staticmethod
    @pytest.mark.asyncio
    async def test_download_file() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.download_file("msg_1")
        expect_equal(result, None, "ERP download_file 应返回 None")

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_private_chat() -> None:
        erp = _make_erp()
        from tests.unit.adapters.asserts import expect_equal
        result = await erp.query_private_chat("oc_xyz")
        expect_equal(result, None, "ERP query_private_chat 应返回 None")


TestErpBatchRecall = _TestErpBatchRecall
TestErpBatchSendOTO = _TestErpBatchSendOTO
TestErpEmotion = _TestErpEmotion
TestErpAiSkill = _TestErpAiSkill
TestErpPlugin = _TestErpPlugin
TestErpGroupMgmt = _TestErpGroupMgmt
TestErpDingMessage = _TestErpDingMessage
TestErpCardAdvanced = _TestErpCardAdvanced
TestErpRecallDing = _TestErpRecallDing


__all__ = [
    "TestErpBatchRecall",
    "TestErpBatchSendOTO",
    "TestErpEmotion",
    "TestErpAiSkill",
    "TestErpPlugin",
    "TestErpGroupMgmt",
    "TestErpDingMessage",
    "TestErpCardAdvanced",
    "TestErpRecallDing",
]
