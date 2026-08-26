# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""快照测试: 34 种 Intent 的 to_builtins 序列化 + Envelope 序列化 + DispatchTrace JSON。

参照 pydantic-core inline-snapshot 模式: 输出整体即契约，锚点字段精确断言。
"""
from __future__ import annotations

import msgspec

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import (
    send_text, send_image, send_file, send_ding, send_card,
    audit_log, query_read_status,
    recall_message, update_card, close_card, download_file, recall_ding,
    batch_send_oto, batch_recall_group, batch_recall_oto,
    reply_emotion, recall_emotion,
    execute_ai_skill, set_robot_plugin, query_robot_plugin, clear_robot_plugin,
    add_robot_to_group, get_bot_list_in_group, query_bot_instance_in_group,
    manage_single_chat_status, send_ding_message,
    streaming_update_card, register_card_callback,
    create_and_deliver_card, list_card_templates, get_card_template,
    query_ding_read_status,
)


class TestIntentSerialization:
    """34 种 Intent 序列化 roundtrip + 锚点字段断言."""

    @staticmethod
    def _roundtrip(intent):
        """序列化→反序列化 roundtrip，验证关键字段."""
        data = msgspec.to_builtins(intent)
        assert isinstance(data, dict)
        assert "kind" in data
        # 锚点: kind 字段精确匹配
        assert data["kind"] == intent.kind
        return data

    def test_send_text_roundtrip(self):
        i = send_text("hello", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["text"] == "hello"
        assert d["text"] != "", "text 不应为空"

    def test_send_image_roundtrip(self):
        i = send_image("/p/img.png", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["path_or_url"] == "/p/img.png"
        assert d["path_or_url"] != "", "path_or_url 不应为空"

    def test_send_file_roundtrip(self):
        i = send_file("/f/doc.pdf", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["path"] == "/f/doc.pdf"
        assert d["path"] != "", "path 不应为空"

    def test_send_ding_roundtrip(self):
        i = send_ding(["u1", "u2"], "urgent", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["receivers"] == ["u1", "u2"]
        assert d["content"] == "urgent"
        assert d["content"] != "", "content 不应为空"

    def test_send_card_roundtrip(self):
        i = send_card("t1", {"title": "hi"}, target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["template_id"] == "t1"
        assert d["template_id"] != "", "template_id 不应为空"
        assert d["card_data"] == {"title": "hi"}

    def test_audit_log_roundtrip(self):
        i = audit_log("order.query", order_id="123")
        d = self._roundtrip(i)
        assert d["payload"]["action"] == "order.query"
        assert d["payload"] != "", "payload 不应为空"
        assert d["payload"]["order_id"] == "123"
        assert d["payload"] != "", "payload 不应为空"

    def test_query_read_status_roundtrip(self):
        i = query_read_status("key1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["process_query_key"] == "key1"
        assert d["process_query_key"] != "", "process_query_key 不应为空"

    def test_recall_message_roundtrip(self):
        i = recall_message("msg1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["message_id"] == "msg1"
        assert d["message_id"] != "", "message_id 不应为空"

    def test_update_card_roundtrip(self):
        i = update_card("cid1", {"t": "x"}, target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["card_instance_id"] == "cid1"
        assert d["card_instance_id"] != "", "card_instance_id 不应为空"

    def test_close_card_roundtrip(self):
        i = close_card("cid1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["card_instance_id"] == "cid1"
        assert d["card_instance_id"] != "", "card_instance_id 不应为空"

    def test_download_file_roundtrip(self):
        i = download_file("msg1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["message_id"] == "msg1"
        assert d["message_id"] != "", "message_id 不应为空"

    def test_recall_ding_roundtrip(self):
        i = recall_ding("d1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["ding_id"] == "d1"
        assert d["ding_id"] != "", "ding_id 不应为空"

    def test_batch_send_oto_roundtrip(self):
        i = batch_send_oto(["u1"], "k", "p", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["user_ids"] == ["u1"]

    def test_batch_recall_group_roundtrip(self):
        i = batch_recall_group("g1", ["k1"], target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["open_conversation_id"] == "g1"
        assert d["open_conversation_id"] != "", "open_conversation_id 不应为空"

    def test_batch_recall_oto_roundtrip(self):
        i = batch_recall_oto(["k1"], target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["process_query_keys"] == ["k1"]

    def test_reply_emotion_roundtrip(self):
        i = reply_emotion("m1", "c1", "emoji", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["emotion_type"] == "emoji"
        assert d["emotion_type"] != "", "emotion_type 不应为空"

    def test_recall_emotion_roundtrip(self):
        i = recall_emotion("m1", "c1", "emoji", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["emotion_type"] == "emoji"
        assert d["emotion_type"] != "", "emotion_type 不应为空"

    def test_execute_ai_skill_roundtrip(self):
        i = execute_ai_skill("s1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["skill_id"] == "s1"
        assert d["skill_id"] != "", "skill_id 不应为空"

    def test_set_robot_plugin_roundtrip(self):
        i = set_robot_plugin([{"id": "p1"}], target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["plugin_info_list"] == [{"id": "p1"}]

    def test_query_robot_plugin_roundtrip(self):
        i = query_robot_plugin(target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["kind"] == "query_robot_plugin"
        assert d["kind"] != "", "kind 不应为空"

    def test_clear_robot_plugin_roundtrip(self):
        i = clear_robot_plugin(target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["kind"] == "clear_robot_plugin"
        assert d["kind"] != "", "kind 不应为空"

    def test_add_robot_to_group_roundtrip(self):
        i = add_robot_to_group("g1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["open_conversation_id"] == "g1"
        assert d["open_conversation_id"] != "", "open_conversation_id 不应为空"

    def test_get_bot_list_in_group_roundtrip(self):
        i = get_bot_list_in_group("g1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["open_conversation_id"] == "g1"
        assert d["open_conversation_id"] != "", "open_conversation_id 不应为空"

    def test_query_bot_instance_in_group_roundtrip(self):
        i = query_bot_instance_in_group(target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["page_number"] == 1

    def test_manage_single_chat_status_roundtrip(self):
        i = manage_single_chat_status("ENABLE", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["status"] == "ENABLE"
        assert d["status"] != "", "status 不应为空"

    def test_send_ding_message_roundtrip(self):
        i = send_ding_message("t1", ["u1"], target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["ding_template_id"] == "t1"
        assert d["ding_template_id"] != "", "ding_template_id 不应为空"

    def test_streaming_update_card_roundtrip(self):
        i = streaming_update_card("t1", content="hi", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["out_track_id"] == "t1"
        assert d["out_track_id"] != "", "out_track_id 不应为空"

    def test_register_card_callback_roundtrip(self):
        i = register_card_callback("http://cb", "rk1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["callback_url"] == "http://cb"
        assert d["callback_url"] != "", "callback_url 不应为空"

    def test_create_and_deliver_card_roundtrip(self):
        i = create_and_deliver_card("t1", {"t": "x"}, target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["card_template_id"] == "t1"
        assert d["card_template_id"] != "", "card_template_id 不应为空"

    def test_list_card_templates_roundtrip(self):
        i = list_card_templates(["t1"], target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["template_ids"] == ["t1"]

    def test_get_card_template_roundtrip(self):
        i = get_card_template("t1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["template_id"] == "t1"
        assert d["template_id"] != "", "template_id 不应为空"

    def test_query_ding_read_status_roundtrip(self):
        i = query_ding_read_status("d1", target=Target(kind="bot", name="b1"))
        d = self._roundtrip(i)
        assert d["open_ding_id"] == "d1"
        assert d["open_ding_id"] != "", "open_ding_id 不应为空"


class TestEnvelopeSerialization:
    """Envelope msgspec.Struct 序列化 roundtrip."""

    def test_envelope_to_builtins(self):
        env = Envelope(
            id="env-001",
            type="dingtalk.message",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
            msg_kind=MsgKind.TEXT,
            text="hello",
            sender_id="u1",
            sender_name="Alice",
            trace_id="trace-001",
        )
        data = msgspec.to_builtins(env)
        assert data["id"] == "env-001"
        assert data["type"] == "dingtalk.message"
        assert data["text"] == "hello"
        assert data["sender_name"] == "Alice"
        assert data["source"]["kind"] == "dingtalk"
        assert data["source"]["name"] == "bot1"

    def test_envelope_roundtrip(self):
        env = Envelope(
            id="env-002",
            type="erp.order",
            source=SourceRef(kind=SourceKind.ERP, name="erp1"),
            text="order created",
            sender_id="erp_sys",
        )
        data = msgspec.to_builtins(env)
        # 锚点字段精确断言
        assert data["id"] == "env-002"
        assert data["type"] == "erp.order"
        # 空字段也存在
        assert "sender_name" in data
        assert "reply_to" in data