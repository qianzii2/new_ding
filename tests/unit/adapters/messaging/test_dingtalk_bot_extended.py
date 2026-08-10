# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""BotInstance 扩展功能测试: 批量操作/表情/AI技能/插件/群机器人/Ding关联/卡片高级."""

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
    """Mock bot._token.access_token."""
    bot._token = MagicMock()
    bot._token.access_token = "fake_access_token"
    bot._token._sdk_config = MagicMock()


# ============================================================
# 批量操作测试
# ============================================================


class _TestBatchSendOTO:
    """批量发送单聊测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_send_oto_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "batch_send_otowith_options", return_value=MagicMock()
        ) as mock:
            result = await bot.batch_send_oto(
                user_ids=["u1", "u2"], msg_key="ORDER_NOTIFY", msg_param='{"key": "value"}',
            )
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "批量发送应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


class _TestBatchRecallGroup:
    """批量撤回群消息测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_group_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "batch_recall_group_with_options", return_value=MagicMock()
        ) as mock:
            result = await bot.batch_recall_group(
                open_conversation_id="oc_xyz",
                process_query_keys=["p1", "p2"],
            )
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "批量撤回群应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_group_disabled() -> None:
        bot = _make_bot()
        _mock_token(bot)
        bot._enable_recall = False
        from tests.unit.adapters.asserts import expect_false
        result = await bot.batch_recall_group("oc_xyz", ["p1"])
        expect_false(result, "撤回关闭时应返回 False")


class _TestBatchRecallOTO:
    """批量撤回单聊测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_batch_recall_oto_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "batch_recall_otowith_options", return_value=MagicMock()
        ) as mock:
            result = await bot.batch_recall_oto(process_query_keys=["p1", "p2"])
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "批量撤回单聊应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


# ============================================================
# 表情互动测试
# ============================================================


class _TestReplyEmotion:
    """回复表情测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_reply_emoji_emotion() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "robot_reply_emotion_with_options", return_value=MagicMock()
        ) as mock:
            result = await bot.reply_emotion(
                open_msg_id="msg_123",
                open_conversation_id="oc_abc",
                emotion_type="emoji",
                emotion_name="smile",
            )
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "回复表情应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_reply_text_emotion() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "robot_reply_emotion_with_options", return_value=MagicMock()
        ):
            result = await bot.reply_emotion(
                open_msg_id="msg_456",
                open_conversation_id="oc_def",
                emotion_type="text",
                text_emotion={"content": "[OK]"},
            )
        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "回复文字表情应成功")


class _TestRecallEmotion:
    """撤回表情测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_recall_emotion_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "robot_recall_emotion_with_options", return_value=MagicMock()
        ) as mock:
            result = await bot.recall_emotion(
                open_msg_id="msg_789",
                open_conversation_id="oc_ghi",
                emotion_type="emoji",
                emotion_name="smile",
            )
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "撤回表情应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


# ============================================================
# AI 技能测试
# ============================================================


class _TestExecuteAiSkill:
    """AI 技能执行测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_ai_skill_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_resp = MagicMock()
        mock_resp.body.output = {"result": "success"}
        with patch.object(
            bot._robot_client, "execute_robot_ai_skill_with_options", return_value=mock_resp
        ):
            result = await bot.execute_ai_skill(
                skill_id="translate",
                input_data={"text": "hello"},
            )
        from tests.unit.adapters.asserts import expect_true
        expect_true(result is not None, "AI 技能应返回结果")
        expect_true(
            result["output"]["result"] == "success", "输出内容应正确",
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_ai_skill_with_context() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_resp = MagicMock()
        mock_resp.body.output = {"answer": "42"}
        with patch.object(
            bot._robot_client, "execute_robot_ai_skill_with_options", return_value=mock_resp
        ):
            result = await bot.execute_ai_skill(
                skill_id="qa",
                input_data={"q": "What's the answer?"},
                context={"user_id": "u1"},
            )
        from tests.unit.adapters.asserts import expect_true
        expect_true(result["output"]["answer"] == "42", "上下文模式输出应正确")

    @staticmethod
    @pytest.mark.asyncio
    async def test_execute_ai_skill_failure() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client,
            "execute_robot_ai_skill_with_options",
            side_effect=Exception("AI service down"),
        ):
            from tests.unit.adapters.asserts import expect_equal
            result = await bot.execute_ai_skill("translate", {"text": "hello"})
            expect_equal(result, None, "失败时应返回 None")


# ============================================================
# 插件管理测试
# ============================================================


class _TestSetRobotPlugin:
    """设置插件测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_set_plugin_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "set_robot_plugin_with_options", return_value=MagicMock()
        ) as mock:
            result = await bot.set_robot_plugin(
                plugin_info_list=[{"plugin_id": "p1", "status": "ENABLE"}],
            )
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "设置插件应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


class _TestQueryRobotPlugin:
    """查询插件测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_plugin_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_resp = MagicMock()
        mock_resp.body.plugin_info_list = [{"plugin_id": "p1"}, {"plugin_id": "p2"}]
        with patch.object(
            bot._robot_client, "query_robot_plugin_with_options", return_value=mock_resp
        ):
            result = await bot.query_robot_plugin()
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(len(result), 2, "应返回 2 个插件")


class _TestClearRobotPlugin:
    """清除插件测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_clear_plugin_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client, "clear_robot_plugin_with_options", return_value=MagicMock()
        ) as mock:
            result = await bot.clear_robot_plugin()
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "清除插件应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


# ============================================================
# 群机器人管理测试
# ============================================================


class _TestAddRobotToGroup:
    """添加机器人到群测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_add_robot_to_group_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client,
            "add_org_robot_instance_to_group_with_options",
            return_value=MagicMock(),
        ) as mock:
            result = await bot.add_robot_to_group("oc_group1")
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "添加机器人应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


class _TestGetBotListInGroup:
    """查询群机器人测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_bot_list_in_group_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_resp = MagicMock()
        mock_resp.body.bot_list = [{"bot_id": "b1"}, {"bot_id": "b2"}]
        with patch.object(
            bot._robot_client, "get_bot_list_in_group_with_options", return_value=mock_resp
        ):
            result = await bot.get_bot_list_in_group("oc_group1")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(len(result), 2, "应返回 2 个机器人")


class _TestQueryBotInstanceInGroup:
    """查询机器人所在群测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_bot_instance_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_resp = MagicMock()
        mock_resp.body.list = [{"open_conversation_id": "oc1"}]
        mock_resp.body.has_more = False
        with patch.object(
            bot._robot_client,
            "query_bot_instance_in_group_info_with_options",
            return_value=mock_resp,
        ):
            result = await bot.query_bot_instance_in_group(page_number=1, page_size=20)
        from tests.unit.adapters.asserts import expect_true
        expect_true(result is not None, "应返回结果")
        expect_true(len(result["list"]) == 1, "列表应包含 1 项")


# ============================================================
# 单聊状态管理测试
# ============================================================


class _TestManageSingleChatStatus:
    """单聊状态管理测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_enable_single_chat_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client,
            "manage_single_chat_robot_status_with_options",
            return_value=MagicMock(),
        ) as mock:
            result = await bot.manage_single_chat_status("ENABLE")
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "启用单聊应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_disable_single_chat_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client,
            "manage_single_chat_robot_status_with_options",
            return_value=MagicMock(),
        ):
            result = await bot.manage_single_chat_status("DISABLE")
        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "禁用单聊应成功")


# ============================================================
# Ding 关联消息测试
# ============================================================


class _TestSendDingMessage:
    """发送 Ding 关联消息测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_send_ding_message_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        with patch.object(
            bot._robot_client,
            "send_robot_ding_message_with_options",
            return_value=MagicMock(),
        ) as mock:
            result = await bot.send_ding_message(
                ding_template_id="dt_001",
                receiver_user_id_list=["u1", "u2"],
                open_conversation_id="oc_xyz",
                content_params={"k": "v"},
            )
        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "发送 Ding 关联消息应成功")
        expect_equal(mock.call_count, 1, "应调用 1 次 SDK")


class _TestQueryDingReadStatus:
    """查询 Ding 已读测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_query_ding_read_status_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_resp = MagicMock()
        mock_resp.body.read_count = 2
        mock_resp.body.unread_count = 1
        mock_resp.body.read_user_id_list = ["u1", "u2"]
        with patch.object(
            bot._robot_client,
            "query_robot_ding_read_status_with_options",
            return_value=mock_resp,
        ):
            result = await bot.query_ding_read_status("ding_123")
        from tests.unit.adapters.asserts import expect_equal
        expect_equal(result["read_count"], 2, "已读数应为 2")
        expect_equal(result["unread_count"], 1, "未读数应为 1")
        expect_equal(len(result["read_user_ids"]), 2, "已读用户列表长度应为 2")


# ============================================================
# 卡片高级操作测试
# ============================================================


class _TestStreamingUpdateCard:
    """流式更新卡片测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_streaming_update_chunk() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_card.streaming_update.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.streaming_update_card(
            out_track_id="track_1",
            content="hello",
            guid="g_1",
            key="k_1",
        )

        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "流式更新应成功")
        expect_equal(mock_card.streaming_update.call_count, 1, "应调用 1 次 SDK")

    @staticmethod
    @pytest.mark.asyncio
    async def test_streaming_finalize() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_card.streaming_update.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.streaming_update_card(
            out_track_id="track_2",
            content="final content",
            is_full=True,
            is_finalize=True,
        )

        from tests.unit.adapters.asserts import expect_true
        expect_true(result, "最终化流式更新应成功")

    @staticmethod
    @pytest.mark.asyncio
    async def test_streaming_update_disabled() -> None:
        bot = _make_bot()
        _mock_token(bot)
        bot._enable_card_update = False
        from tests.unit.adapters.asserts import expect_false
        result = await bot.streaming_update_card("track_3", "content")
        expect_false(result, "卡片功能关闭时应返回 False")


class _TestRegisterCardCallback:
    """注册卡片回调测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_register_callback_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_card.register_callback.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.register_card_callback(
            callback_url="https://example.com/callback",
            callback_route_key="route_1",
            api_secret="secret_xyz",
        )

        from tests.unit.adapters.asserts import expect_true, expect_equal
        expect_true(result, "注册回调应成功")
        expect_equal(mock_card.register_callback.call_count, 1, "应调用 1 次 SDK")


class _TestCreateAndDeliverCard:
    """创建并发送卡片测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_create_and_deliver_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.body.out_track_id = "track_new"
        mock_card.create_and_deliver.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.create_and_deliver_card(
            card_template_id="tmpl_1",
            card_data={"title": "Hi"},
            user_id="u_1",
        )

        from tests.unit.adapters.asserts import expect_true
        expect_true(result is not None, "应返回 track ID")


class _TestListCardTemplates:
    """列出卡片模板测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_all_templates() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.body.card_template_list = [{"id": "t1"}, {"id": "t2"}]
        mock_card.list_template.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.list_card_templates()

        from tests.unit.adapters.asserts import expect_equal
        expect_equal(len(result), 2, "应返回 2 个模板")

    @staticmethod
    @pytest.mark.asyncio
    async def test_list_specific_templates() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.body.card_template_list = [{"id": "t1"}]
        mock_card.list_template.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.list_card_templates(template_ids=["t1"])

        from tests.unit.adapters.asserts import expect_equal
        expect_equal(len(result), 1, "应返回 1 个模板")


class _TestGetCardTemplate:
    """查询卡片模板测试."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_get_template_success() -> None:
        bot = _make_bot()
        _mock_token(bot)
        mock_card = MagicMock()
        mock_resp = MagicMock()
        mock_resp.body = {"template_id": "t1", "content": "data"}
        mock_card.get_template.return_value = mock_resp
        bot._card_client = mock_card

        result = await bot.get_card_template("t1")

        from tests.unit.adapters.asserts import expect_true
        expect_true(result is not None, "应返回模板")
        expect_true(result["template_id"] == "t1", "模板 ID 应正确")


# ============================================================
# 导出所有测试类
# ============================================================


TestBatchSendOTO = _TestBatchSendOTO
TestBatchRecallGroup = _TestBatchRecallGroup
TestBatchRecallOTO = _TestBatchRecallOTO
TestReplyEmotion = _TestReplyEmotion
TestRecallEmotion = _TestRecallEmotion
TestExecuteAiSkill = _TestExecuteAiSkill
TestSetRobotPlugin = _TestSetRobotPlugin
TestQueryRobotPlugin = _TestQueryRobotPlugin
TestClearRobotPlugin = _TestClearRobotPlugin
TestAddRobotToGroup = _TestAddRobotToGroup
TestGetBotListInGroup = _TestGetBotListInGroup
TestQueryBotInstanceInGroup = _TestQueryBotInstanceInGroup
TestManageSingleChatStatus = _TestManageSingleChatStatus
TestSendDingMessage = _TestSendDingMessage
TestQueryDingReadStatus = _TestQueryDingReadStatus
TestStreamingUpdateCard = _TestStreamingUpdateCard
TestRegisterCardCallback = _TestRegisterCardCallback
TestCreateAndDeliverCard = _TestCreateAndDeliverCard
TestListCardTemplates = _TestListCardTemplates
TestGetCardTemplate = _TestGetCardTemplate


__all__ = [
    "TestBatchSendOTO",
    "TestBatchRecallGroup",
    "TestBatchRecallOTO",
    "TestReplyEmotion",
    "TestRecallEmotion",
    "TestExecuteAiSkill",
    "TestSetRobotPlugin",
    "TestQueryRobotPlugin",
    "TestClearRobotPlugin",
    "TestAddRobotToGroup",
    "TestGetBotListInGroup",
    "TestQueryBotInstanceInGroup",
    "TestManageSingleChatStatus",
    "TestSendDingMessage",
    "TestQueryDingReadStatus",
    "TestStreamingUpdateCard",
    "TestRegisterCardCallback",
    "TestCreateAndDeliverCard",
    "TestListCardTemplates",
    "TestGetCardTemplate",
]
