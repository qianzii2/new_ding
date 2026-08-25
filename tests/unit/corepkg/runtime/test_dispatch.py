# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_send_one 完整 dispatch 测试: 31 种 Intent kind 的路由.

覆盖应测项: E012-E014

测试策略:
- 每个 handler 验证 capability 检查 + 方法调用
- Mock peer 实现全部 31 个方法
- 正向断言: 正确 kind 调用正确 peer 方法
- 反向断言: 未知 kind 返回 success=True，capability 不支持返回错误
"""

from __future__ import annotations

from typing import Any

import msgspec
import pytest

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    send_text,
    send_image,
    send_file,
    send_ding,
    send_card,
    audit_log,
    raise_command,
    query_read_status,
    recall_message,
    update_card,
    close_card,
    download_file,
    recall_ding,
    batch_send_oto,
    batch_recall_group,
    batch_recall_oto,
    reply_emotion,
    recall_emotion,
    execute_ai_skill,
    set_robot_plugin,
    query_robot_plugin,
    clear_robot_plugin,
    add_robot_to_group,
    get_bot_list_in_group,
    query_bot_instance_in_group,
    manage_single_chat_status,
    send_ding_message,
    streaming_update_card,
    register_card_callback,
    create_and_deliver_card,
    list_card_templates,
    get_card_template,
    query_ding_read_status,
)
from corepkg.runtime.ports import (
    AICapability,
    BatchCapability,
    CardCapability,
    CoreChannel,
    DingCapability,
    DownloadCapability,
    EmotionCapability,
    GroupCapability,
    PluginCapability,
    QueryCapability,
    RecallCapability,
)
from corepkg.runtime.sender import _send_one
from tests.conftest import assert_protocol_compliant


# ---- 全能力 Mock Peer ----

class _FullCapPeer:
    """实现所有 CoreChannel + 10 个 Capability 的 mock peer."""

    def __init__(self, name: str = "test_peer") -> None:
        self.name = name
        self.calls: list[dict[str, Any]] = []

    def _record(self, method: str, **kw: Any) -> None:
        self.calls.append({"method": method, **kw})

    # CoreChannel
    async def send_text(self, content: str, *, at=None, is_at_all=False, **kw: Any) -> bool:
        self._record("send_text", content=content, at=at, is_at_all=is_at_all)
        return True

    async def send_image(self, path_or_url: str, **kw: Any) -> bool:
        self._record("send_image", path_or_url=path_or_url)
        return True

    async def send_file(self, path: str, **kw: Any) -> bool:
        self._record("send_file", path=path)
        return True

    async def stop(self) -> None:
        pass

    # Ding
    async def send_ding(self, receivers, content, *, remind_type=1, call_voice=False) -> str:
        self._record("send_ding", receivers=receivers, content=content)
        return "ding-id"

    async def recall_ding(self, ding_id: str) -> bool:
        self._record("recall_ding", ding_id=ding_id)
        return True

    # Card
    async def send_card(self, template_id, card_data, *, callback_type="STREAM",
                        callback_route_key="", at_sender=False, at_all=False,
                        support_forward=True, **kw: Any) -> str:
        self._record("send_card", template_id=template_id)
        return "card-instance-id"

    async def update_card(self, card_instance_id, card_data, *, callback_route_key="") -> bool:
        self._record("update_card", card_instance_id=card_instance_id)
        return True

    async def close_card(self, card_instance_id, *, callback_route_key="") -> bool:
        self._record("close_card", card_instance_id=card_instance_id)
        return True

    async def streaming_update_card(self, out_track_id, content="", *, guid="", key="",
                                    is_full=False, is_finalize=False, is_error=False) -> bool:
        self._record("streaming_update_card", out_track_id=out_track_id)
        return True

    async def register_card_callback(self, callback_url, callback_route_key, api_secret="",
                                     *, force_update=False) -> bool:
        self._record("register_card_callback", callback_route_key=callback_route_key)
        return True

    async def create_and_deliver_card(self, card_template_id, card_data, *, user_id="",
                                      out_track_id="", open_space_id="",
                                      callback_route_key="", callback_type="STREAM",
                                      im_robot_open_space_model=None,
                                      im_group_open_space_model=None) -> str:
        self._record("create_and_deliver_card", card_template_id=card_template_id)
        return "track-id"

    async def list_card_templates(self, template_ids=None) -> list:
        self._record("list_card_templates")
        return []

    async def get_card_template(self, template_id) -> dict:
        self._record("get_card_template", template_id=template_id)
        return {}

    # Query
    async def query_read_status(self, process_query_key, *, window=None):
        self._record("query_read_status", process_query_key=process_query_key)
        return object()

    async def query_ding_read_status(self, open_ding_id) -> dict:
        self._record("query_ding_read_status", open_ding_id=open_ding_id)
        return {}

    # Recall
    async def recall_message(self, message_id, *, msg_type="sampleText", window=None) -> bool:
        self._record("recall_message", message_id=message_id)
        return True

    async def query_private_chat(self, open_conversation_id, *, cursor=0, size=20) -> dict:
        return {}

    # Batch
    async def batch_send_oto(self, user_ids, msg_key, msg_param) -> bool:
        self._record("batch_send_oto", user_ids=user_ids)
        return True

    async def batch_recall_group(self, open_conversation_id, process_query_keys, chatbot_id="") -> bool:
        self._record("batch_recall_group", open_conversation_id=open_conversation_id)
        return True

    async def batch_recall_oto(self, process_query_keys) -> bool:
        self._record("batch_recall_oto")
        return True

    # Emotion
    async def reply_emotion(self, open_msg_id, open_conversation_id, emotion_type,
                            emotion_name="", text_emotion=None) -> bool:
        self._record("reply_emotion", emotion_type=emotion_type)
        return True

    async def recall_emotion(self, open_msg_id, open_conversation_id, emotion_type,
                             emotion_name="", text_emotion=None) -> bool:
        self._record("recall_emotion", emotion_type=emotion_type)
        return True

    # AI
    async def execute_ai_skill(self, skill_id, input_data=None, context=None) -> dict:
        self._record("execute_ai_skill", skill_id=skill_id)
        return {}

    # Plugin
    async def set_robot_plugin(self, plugin_info_list) -> bool:
        self._record("set_robot_plugin")
        return True

    async def query_robot_plugin(self) -> list:
        self._record("query_robot_plugin")
        return []

    async def clear_robot_plugin(self) -> bool:
        self._record("clear_robot_plugin")
        return True

    # Group
    async def add_robot_to_group(self, open_conversation_id) -> bool:
        self._record("add_robot_to_group")
        return True

    async def get_bot_list_in_group(self, open_conversation_id) -> list:
        self._record("get_bot_list_in_group")
        return []

    async def query_bot_instance_in_group(self, *, page_number=1, page_size=20) -> dict:
        self._record("query_bot_instance_in_group")
        return {}

    async def manage_single_chat_status(self, status) -> bool:
        self._record("manage_single_chat_status", status=status)
        return True

    async def send_ding_message(self, ding_template_id, receiver_user_id_list, *,
                                open_conversation_id="", content_params=None) -> bool:
        self._record("send_ding_message", ding_template_id=ding_template_id)
        return True

    # Download
    async def download_file(self, message_id, *, save_path=None):
        self._record("download_file", message_id=message_id)
        return b"file content"


# ---- 仅 CoreChannel 的 peer (无 capability) ----

class _MinimalPeer:
    """仅实现 CoreChannel，无任何 Capability."""

    def __init__(self, name: str = "minimal") -> None:
        self.name = name

    async def send_text(self, content, *, at=None, is_at_all=False, **kw: Any) -> bool:
        return True

    async def send_image(self, path_or_url, **kw: Any) -> bool:
        return True

    async def send_file(self, path, **kw: Any) -> bool:
        return True

    async def stop(self) -> None:
        pass


# ---- 契约验证 ----

# 确保 mock peer 满足 Protocol 契约，防止 mock 与真实接口漂移
assert_protocol_compliant(_FullCapPeer("test"), CoreChannel, label="_FullCapPeer.CoreChannel")
assert_protocol_compliant(_FullCapPeer("test"), DingCapability, label="_FullCapPeer.DingCapability")
assert_protocol_compliant(_FullCapPeer("test"), CardCapability, label="_FullCapPeer.CardCapability")
assert_protocol_compliant(_FullCapPeer("test"), QueryCapability, label="_FullCapPeer.QueryCapability")
assert_protocol_compliant(_FullCapPeer("test"), RecallCapability, label="_FullCapPeer.RecallCapability")
assert_protocol_compliant(_FullCapPeer("test"), BatchCapability, label="_FullCapPeer.BatchCapability")
assert_protocol_compliant(_FullCapPeer("test"), EmotionCapability, label="_FullCapPeer.EmotionCapability")
assert_protocol_compliant(_FullCapPeer("test"), AICapability, label="_FullCapPeer.AICapability")
assert_protocol_compliant(_FullCapPeer("test"), PluginCapability, label="_FullCapPeer.PluginCapability")
assert_protocol_compliant(_FullCapPeer("test"), GroupCapability, label="_FullCapPeer.GroupCapability")
assert_protocol_compliant(_FullCapPeer("test"), DownloadCapability, label="_FullCapPeer.DownloadCapability")
assert_protocol_compliant(_MinimalPeer("test"), CoreChannel, label="_MinimalPeer.CoreChannel")

# ---- Fixtures ----

@pytest.fixture
def full_peer() -> _FullCapPeer:
    return _FullCapPeer()


@pytest.fixture
def minimal_peer() -> _MinimalPeer:
    return _MinimalPeer()


# ---- 基础发送测试 ----

class TestBasicSend:
    """基础发送 (text/image/file) — 无需 capability 检查."""

    @pytest.mark.asyncio
    async def test_send_text(self, full_peer: _FullCapPeer) -> None:
        intent = send_text("hello", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "send_text"
        assert full_peer.calls[0]["content"] == "hello"

    @pytest.mark.asyncio
    async def test_send_image(self, full_peer: _FullCapPeer) -> None:
        intent = send_image("/img.png", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "send_image"

    @pytest.mark.asyncio
    async def test_send_file(self, full_peer: _FullCapPeer) -> None:
        intent = send_file("/doc.pdf", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "send_file"

    @pytest.mark.asyncio
    async def test_basic_send_on_minimal_peer(self, minimal_peer: _MinimalPeer) -> None:
        """基础发送在无 capability 的 peer 上也应成功."""
        intent = send_text("hello", target=Target(kind="bot", name="test"))
        result = await _send_one(minimal_peer, intent)
        assert result.success


# ---- Capability 检查测试 ----

class TestCapabilityCheck:
    """capability 不支持时返回错误."""

    @pytest.mark.asyncio
    async def test_send_ding_rejected_on_minimal_peer(self, minimal_peer: _MinimalPeer) -> None:
        intent = send_ding(["u1"], "urgent", target=Target(kind="bot", name="test"))
        result = await _send_one(minimal_peer, intent)
        assert not result.success
        assert "不支持" in (result.error or "")

    @pytest.mark.asyncio
    async def test_send_card_rejected_on_minimal_peer(self, minimal_peer: _MinimalPeer) -> None:
        intent = send_card("t1", {}, target=Target(kind="bot", name="test"))
        result = await _send_one(minimal_peer, intent)
        assert not result.success
        assert "不支持" in (result.error or "")

    @pytest.mark.asyncio
    async def test_query_read_status_rejected_on_minimal_peer(self, minimal_peer: _MinimalPeer) -> None:
        intent = query_read_status("key1", target=Target(kind="bot", name="test"))
        result = await _send_one(minimal_peer, intent)
        assert not result.success
        assert "不支持" in (result.error or "")


# ---- 全量 dispatch 测试 ----

class TestFullDispatch:
    """31 种 Intent kind 的路由."""

    @pytest.mark.asyncio
    async def test_send_ding(self, full_peer: _FullCapPeer) -> None:
        intent = send_ding(["u1", "u2"], "urgent", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "send_ding"

    @pytest.mark.asyncio
    async def test_recall_ding(self, full_peer: _FullCapPeer) -> None:
        intent = recall_ding("d1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "recall_ding"

    @pytest.mark.asyncio
    async def test_send_card(self, full_peer: _FullCapPeer) -> None:
        intent = send_card("t1", {"title": "hi"}, target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "send_card"

    @pytest.mark.asyncio
    async def test_update_card(self, full_peer: _FullCapPeer) -> None:
        intent = update_card("c1", {"t": "x"}, target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "update_card"

    @pytest.mark.asyncio
    async def test_close_card(self, full_peer: _FullCapPeer) -> None:
        intent = close_card("c1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "close_card"

    @pytest.mark.asyncio
    async def test_streaming_update_card(self, full_peer: _FullCapPeer) -> None:
        intent = streaming_update_card("t1", content="hi", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "streaming_update_card"

    @pytest.mark.asyncio
    async def test_register_card_callback(self, full_peer: _FullCapPeer) -> None:
        intent = register_card_callback("http://cb", "rk1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "register_card_callback"

    @pytest.mark.asyncio
    async def test_create_and_deliver_card(self, full_peer: _FullCapPeer) -> None:
        intent = create_and_deliver_card("t1", {"t": "x"}, target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "create_and_deliver_card"

    @pytest.mark.asyncio
    async def test_list_card_templates(self, full_peer: _FullCapPeer) -> None:
        intent = list_card_templates(["t1"], target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "list_card_templates"

    @pytest.mark.asyncio
    async def test_get_card_template(self, full_peer: _FullCapPeer) -> None:
        intent = get_card_template("t1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "get_card_template"

    @pytest.mark.asyncio
    async def test_query_read_status(self, full_peer: _FullCapPeer) -> None:
        intent = query_read_status("key1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "query_read_status"

    @pytest.mark.asyncio
    async def test_query_ding_read_status(self, full_peer: _FullCapPeer) -> None:
        intent = query_ding_read_status("d1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "query_ding_read_status"

    @pytest.mark.asyncio
    async def test_recall_message(self, full_peer: _FullCapPeer) -> None:
        intent = recall_message("msg1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "recall_message"

    @pytest.mark.asyncio
    async def test_batch_send_oto(self, full_peer: _FullCapPeer) -> None:
        intent = batch_send_oto(["u1"], "k", "p", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "batch_send_oto"

    @pytest.mark.asyncio
    async def test_batch_recall_group(self, full_peer: _FullCapPeer) -> None:
        intent = batch_recall_group("g1", ["k1"], target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "batch_recall_group"

    @pytest.mark.asyncio
    async def test_batch_recall_oto(self, full_peer: _FullCapPeer) -> None:
        intent = batch_recall_oto(["k1"], target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "batch_recall_oto"

    @pytest.mark.asyncio
    async def test_reply_emotion(self, full_peer: _FullCapPeer) -> None:
        intent = reply_emotion("m1", "c1", "emoji", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "reply_emotion"

    @pytest.mark.asyncio
    async def test_recall_emotion(self, full_peer: _FullCapPeer) -> None:
        intent = recall_emotion("m1", "c1", "emoji", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "recall_emotion"

    @pytest.mark.asyncio
    async def test_execute_ai_skill(self, full_peer: _FullCapPeer) -> None:
        intent = execute_ai_skill("s1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "execute_ai_skill"

    @pytest.mark.asyncio
    async def test_set_robot_plugin(self, full_peer: _FullCapPeer) -> None:
        intent = set_robot_plugin([{"id": "p1"}], target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "set_robot_plugin"

    @pytest.mark.asyncio
    async def test_query_robot_plugin(self, full_peer: _FullCapPeer) -> None:
        intent = query_robot_plugin(target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "query_robot_plugin"

    @pytest.mark.asyncio
    async def test_clear_robot_plugin(self, full_peer: _FullCapPeer) -> None:
        intent = clear_robot_plugin(target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "clear_robot_plugin"

    @pytest.mark.asyncio
    async def test_add_robot_to_group(self, full_peer: _FullCapPeer) -> None:
        intent = add_robot_to_group("g1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "add_robot_to_group"

    @pytest.mark.asyncio
    async def test_get_bot_list_in_group(self, full_peer: _FullCapPeer) -> None:
        intent = get_bot_list_in_group("g1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "get_bot_list_in_group"

    @pytest.mark.asyncio
    async def test_query_bot_instance_in_group(self, full_peer: _FullCapPeer) -> None:
        intent = query_bot_instance_in_group(target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "query_bot_instance_in_group"

    @pytest.mark.asyncio
    async def test_manage_single_chat_status(self, full_peer: _FullCapPeer) -> None:
        intent = manage_single_chat_status("ENABLE", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "manage_single_chat_status"

    @pytest.mark.asyncio
    async def test_send_ding_message(self, full_peer: _FullCapPeer) -> None:
        intent = send_ding_message("t1", ["u1"], target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "send_ding_message"

    @pytest.mark.asyncio
    async def test_download_file(self, full_peer: _FullCapPeer) -> None:
        intent = download_file("msg1", target=Target(kind="bot", name="test"))
        result = await _send_one(full_peer, intent)
        assert result.success
        assert full_peer.calls[0]["method"] == "download_file"


class TestNonSendIntents:
    """非发送类 Intent (audit_log / raise_command)."""

    @pytest.mark.asyncio
    async def test_audit_log_returns_success(self, full_peer: _FullCapPeer) -> None:
        intent = audit_log("order.created", order_id="123")
        result = await _send_one(full_peer, intent)
        assert result.success
        # 反向断言: 不应调用 peer 方法
        assert len(full_peer.calls) == 0

    @pytest.mark.asyncio
    async def test_raise_command_returns_success(self, full_peer: _FullCapPeer) -> None:
        cmd = type("FakeCmd", (), {"kind": "cancel_order"})()
        intent = raise_command(cmd)
        result = await _send_one(full_peer, intent)
        assert result.success
        assert len(full_peer.calls) == 0

    @pytest.mark.asyncio
    async def test_unknown_kind_returns_success(self, full_peer: _FullCapPeer) -> None:
        """未知 kind 返回 success=True (不可识别即不报错)."""

        class FakeIntent(msgspec.Struct, frozen=True, kw_only=True):
            kind: str = "unknown_kind"
            target: Any = None
            trace_id: str = ""
            env_id: str = ""

        intent = FakeIntent()
        result = await _send_one(full_peer, intent)
        assert result.success
        assert len(full_peer.calls) == 0