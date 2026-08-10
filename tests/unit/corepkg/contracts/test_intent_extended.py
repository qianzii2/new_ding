# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 工厂函数 + 序列化测试: 覆盖全部新增 Intent 类型."""

from __future__ import annotations

from unittest.mock import MagicMock

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    AddRobotToGroupIntent,
    BatchRecallGroupIntent,
    BatchRecallOTOIntent,
    BatchSendOTOIntent,
    ClearRobotPluginIntent,
    CloseCardIntent,
    CreateAndDeliverCardIntent,
    DownloadFileIntent,
    ExecuteAiSkillIntent,
    GetBotListInGroupIntent,
    GetCardTemplateIntent,
    ListCardTemplatesIntent,
    ManageSingleChatStatusIntent,
    QueryBotInstanceInGroupIntent,
    QueryDingReadStatusIntent,
    QueryRobotPluginIntent,
    RecallDingIntent,
    RecallEmotionIntent,
    RecallMessageIntent,
    RegisterCardCallbackIntent,
    ReplyEmotionIntent,
    SendDingMessageIntent,
    SetRobotPluginIntent,
    StreamingUpdateCardIntent,
    UpdateCardIntent,
    add_robot_to_group,
    audit_log,
    batch_recall_group,
    batch_recall_oto,
    batch_send_oto,
    clear_robot_plugin,
    close_card,
    create_and_deliver_card,
    download_file,
    execute_ai_skill,
    get_bot_list_in_group,
    get_card_template,
    list_card_templates,
    manage_single_chat_status,
    query_bot_instance_in_group,
    query_ding_read_status,
    query_read_status,
    query_robot_plugin,
    raise_command,
    recall_ding,
    recall_emotion,
    recall_message,
    register_card_callback,
    reply_emotion,
    remember,
    send_card,
    send_ding,
    send_ding_message,
    send_file,
    send_image,
    send_text,
    set_robot_plugin,
    stamp_intent,
    streaming_update_card,
    update_card,
)


def _target() -> Target:
    return Target(kind="bot", name="bot1", window="default")


class _TestIntentFactoryBasics:
    """Intent 工厂函数测试 (基础)."""

    @staticmethod
    def test_send_text() -> None:
        i = send_text("hi", target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.text, "hi")
        expect_equal(i.kind, "send_text")

    @staticmethod
    def test_send_image() -> None:
        i = send_image("/x.png", target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "send_image")
        expect_equal(i.path_or_url, "/x.png")

    @staticmethod
    def test_send_file() -> None:
        i = send_file("/f.xlsx", target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "send_file")

    @staticmethod
    def test_send_ding() -> None:
        i = send_ding(["u1"], "urgent", target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "send_ding")
        expect_equal(i.receivers, ["u1"])

    @staticmethod
    def test_send_card() -> None:
        i = send_card("tpl1", {"k": "v"}, target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "send_card")
        expect_equal(i.template_id, "tpl1")

    @staticmethod
    def test_query_read_status() -> None:
        i = query_read_status("p_1", target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "query_read_status")

    @staticmethod
    def test_recall_message() -> None:
        i = recall_message("msg_1", window="default")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "recall_message")
        expect_equal(i.message_id, "msg_1")

    @staticmethod
    def test_update_card() -> None:
        i = update_card("card_1", {"title": "X"})
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "update_card")

    @staticmethod
    def test_close_card() -> None:
        i = close_card("card_1")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "close_card")

    @staticmethod
    def test_download_file() -> None:
        i = download_file("msg_1", save_path="/tmp/f")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "download_file")

    @staticmethod
    def test_recall_ding() -> None:
        i = recall_ding("ding_1")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "recall_ding")


class _TestIntentFactoryExtended:
    """扩展 Intent 工厂函数测试."""

    @staticmethod
    def test_batch_send_oto() -> None:
        i = batch_send_oto(["u1", "u2"], "K", "P")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "batch_send_oto")
        expect_equal(i.msg_key, "K")
        expect_equal(len(i.user_ids), 2)

    @staticmethod
    def test_batch_recall_group() -> None:
        i = batch_recall_group("oc_x", ["p1", "p2"])
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "batch_recall_group")
        expect_equal(len(i.process_query_keys), 2)

    @staticmethod
    def test_batch_recall_oto() -> None:
        i = batch_recall_oto(["p1"])
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "batch_recall_oto")

    @staticmethod
    def test_reply_emotion() -> None:
        i = reply_emotion("msg_1", "oc_1", "emoji", emotion_name="smile")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "reply_emotion")
        expect_equal(i.emotion_name, "smile")

    @staticmethod
    def test_recall_emotion() -> None:
        i = recall_emotion("msg_1", "oc_1", "emoji", emotion_name="smile")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "recall_emotion")

    @staticmethod
    def test_execute_ai_skill() -> None:
        i = execute_ai_skill("translate", {"text": "hi"}, {"ctx": "k"})
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "execute_ai_skill")
        expect_equal(i.skill_id, "translate")
        expect_equal(i.context["ctx"], "k")

    @staticmethod
    def test_set_robot_plugin() -> None:
        i = set_robot_plugin([{"id": "p1", "status": "ENABLE"}])
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "set_robot_plugin")
        expect_equal(len(i.plugin_info_list), 1)

    @staticmethod
    def test_query_robot_plugin() -> None:
        i = query_robot_plugin()
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "query_robot_plugin")

    @staticmethod
    def test_clear_robot_plugin() -> None:
        i = clear_robot_plugin()
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "clear_robot_plugin")

    @staticmethod
    def test_add_robot_to_group() -> None:
        i = add_robot_to_group("oc_xyz")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "add_robot_to_group")
        expect_equal(i.open_conversation_id, "oc_xyz")

    @staticmethod
    def test_get_bot_list_in_group() -> None:
        i = get_bot_list_in_group("oc_xyz")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "get_bot_list_in_group")

    @staticmethod
    def test_query_bot_instance_in_group() -> None:
        i = query_bot_instance_in_group(page_number=2, page_size=50)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "query_bot_instance_in_group")
        expect_equal(i.page_number, 2)

    @staticmethod
    def test_manage_single_chat_status() -> None:
        i = manage_single_chat_status("ENABLE")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "manage_single_chat_status")

    @staticmethod
    def test_send_ding_message() -> None:
        i = send_ding_message("tpl_1", ["u1"], content_params={"k": "v"})
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "send_ding_message")

    @staticmethod
    def test_query_ding_read_status() -> None:
        i = query_ding_read_status("ding_1")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "query_ding_read_status")

    @staticmethod
    def test_streaming_update_card() -> None:
        i = streaming_update_card("track_1", "content", is_finalize=True)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "streaming_update_card")
        expect_equal(i.is_finalize, True)

    @staticmethod
    def test_register_card_callback() -> None:
        i = register_card_callback("url", "route", api_secret="s", force_update=True)
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "register_card_callback")
        expect_equal(i.force_update, True)

    @staticmethod
    def test_create_and_deliver_card() -> None:
        i = create_and_deliver_card("tpl_1", {"k": "v"})
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "create_and_deliver_card")

    @staticmethod
    def test_list_card_templates() -> None:
        i = list_card_templates(["t1", "t2"])
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "list_card_templates")
        expect_equal(len(i.template_ids), 2)

    @staticmethod
    def test_get_card_template() -> None:
        i = get_card_template("t1")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(i.kind, "get_card_template")


class _TestIntentStamp:
    """Intent 元信息注入测试."""

    @staticmethod
    def test_stamp_fills_env_and_trace() -> None:
        i = send_text("hi")
        stamped = stamp_intent(i, env_id="env_1", trace_id="tr_1")
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(stamped.env_id, "env_1")
        expect_equal(stamped.trace_id, "tr_1")

    @staticmethod
    def test_stamp_fills_fallback_target() -> None:
        i = send_text("hi")
        stamped = stamp_intent(i, fallback_target=_target())
        from tests.unit.corepkg._asserts import expect_equal
        expect_equal(stamped.target.name, "bot1")

    @staticmethod
    def test_stamp_preserves_existing() -> None:
        i = send_text("hi", target=Target(kind="bot", name="bot_z", window="w2"))
        stamped = stamp_intent(i, env_id="env_1", trace_id="tr_1")
        from tests.unit.corepkg._asserts import expect_equal
        # target should be preserved (not overwritten)
        expect_equal(stamped.target.name, "bot_z")


# ============================================================
# 导出
# ============================================================


TestIntentFactoryBasics = _TestIntentFactoryBasics
TestIntentFactoryExtended = _TestIntentFactoryExtended
TestIntentStamp = _TestIntentStamp


__all__ = [
    "TestIntentFactoryBasics",
    "TestIntentFactoryExtended",
    "TestIntentStamp",
]
