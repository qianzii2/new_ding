# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""PR #1 stub 移除后 has_capability 语义验证.

核心验证: 删除 ErpInstance 的 23 个 stub 方法后,
has_capability(ErpInstance, XxxCapability) 应正确返回 False,
不再因 hasattr/stub 存在而误判为 True.

覆盖:
- ErpInstance 不支持任何 DingCapability / QueryCapability / RecallCapability
- ErpInstance 不支持任何 BatchCapability / CardCapability / DownloadCapability
- ErpInstance 不支持任何 AICapability / PluginCapability / GroupCapability / EmotionCapability
"""

from __future__ import annotations

import pytest

from adapters.messaging.erp_ws import _ErpInstance
from corepkg.runtime.capabilities import (
    AICapability,
    BatchCapability,
    CardCapability,
    DingCapability,
    DownloadCapability,
    EmotionCapability,
    GroupCapability,
    PluginCapability,
    QueryCapability,
    RecallCapability,
    has_capability,
)


def _make_erp() -> _ErpInstance:
    return _ErpInstance(
        name="test_erp",
        ws_url="ws://localhost:8765",
    )


class _TestErpNoCapability:
    """验证 ErpInstance 对所有 9 个 Capability 都返回 False."""

    # ---- Ding ----
    @staticmethod
    def test_no_ding_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, DingCapability), (
            "ErpInstance 不应支持 DingCapability, send_ding/recall_ding stub 已删除"
        )

    # ---- Query ----
    @staticmethod
    def test_no_query_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, QueryCapability), (
            "ErpInstance 不应支持 QueryCapability, query_read_status 等 stub 已删除"
        )

    # ---- Recall ----
    @staticmethod
    def test_no_recall_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, RecallCapability), (
            "ErpInstance 不应支持 RecallCapability, recall_message 等 stub 已删除"
        )

    # ---- Batch ----
    @staticmethod
    def test_no_batch_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, BatchCapability), (
            "ErpInstance 不应支持 BatchCapability, batch_send_oto 等 stub 已删除"
        )

    # ---- Card ----
    @staticmethod
    def test_no_card_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, CardCapability), (
            "ErpInstance 不应支持 CardCapability, send_card 等 stub 已删除"
        )

    # ---- Download ----
    @staticmethod
    def test_no_download_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, DownloadCapability), (
            "ErpInstance 不应支持 DownloadCapability, download_file stub 已删除"
        )

    # ---- AI ----
    @staticmethod
    def test_no_ai_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, AICapability), (
            "ErpInstance 不应支持 AICapability, execute_ai_skill stub 已删除"
        )

    # ---- Plugin ----
    @staticmethod
    def test_no_plugin_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, PluginCapability), (
            "ErpInstance 不应支持 PluginCapability, set/query/clear_robot_plugin stub 已删除"
        )

    # ---- Group ----
    @staticmethod
    def test_no_group_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, GroupCapability), (
            "ErpInstance 不应支持 GroupCapability, add_robot_to_group 等 stub 已删除"
        )

    # ---- Emotion ----
    @staticmethod
    def test_no_emotion_capability() -> None:
        erp = _make_erp()
        assert not has_capability(erp, EmotionCapability), (
            "ErpInstance 不应支持 EmotionCapability, reply_emotion 等 stub 已删除"
        )


class _TestErpCoreChannelStillWorks:
    """验证删除 stub 后, CoreChannel 方法签名/存在性未受影响."""

    @staticmethod
    def test_send_text_exists() -> None:
        erp = _make_erp()
        assert hasattr(erp, "send_text")
        assert callable(erp.send_text)

    @staticmethod
    def test_send_image_exists() -> None:
        erp = _make_erp()
        assert hasattr(erp, "send_image")
        assert callable(erp.send_image)

    @staticmethod
    def test_send_file_exists() -> None:
        erp = _make_erp()
        assert hasattr(erp, "send_file")
        assert callable(erp.send_file)

    @staticmethod
    def test_stop_exists() -> None:
        erp = _make_erp()
        assert hasattr(erp, "stop")
        assert callable(erp.stop)

    @staticmethod
    def test_connect_exists() -> None:
        erp = _make_erp()
        assert hasattr(erp, "connect")
        assert callable(erp.connect)


class _TestErpStubMethodsGone:
    """验证所有 23 个 stub 方法已从 ErpInstance 中删除.

    若 hasattr 返回 True 且 callable 返回 True, 说明方法仍存在(未删除).
    """

    STUB_METHODS = [
        "send_ding",
        "send_card",
        "query_read_status",
        "recall_message",
        "update_card",
        "close_card",
        "download_file",
        "recall_ding",
        "query_private_chat",
        "batch_send_oto",
        "batch_recall_group",
        "batch_recall_oto",
        "reply_emotion",
        "recall_emotion",
        "execute_ai_skill",
        "set_robot_plugin",
        "query_robot_plugin",
        "clear_robot_plugin",
        "add_robot_to_group",
        "get_bot_list_in_group",
        "query_bot_instance_in_group",
        "manage_single_chat_status",
        "send_ding_message",
        "query_ding_read_status",
        "streaming_update_card",
        "register_card_callback",
        "create_and_deliver_card",
        "list_card_templates",
        "get_card_template",
    ]

    @staticmethod
    @pytest.mark.parametrize("method", STUB_METHODS)
    def test_stub_method_removed(method: str) -> None:
        erp = _make_erp()
        assert not hasattr(erp, method), (
            f"stub 方法 {method!r} 应已删除, hasattr 仍返回 True; "
            "请确认 erp_ws.py 中该方法已不存在"
        )


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestErpNoCapability = _TestErpNoCapability
TestErpCoreChannelStillWorks = _TestErpCoreChannelStillWorks
TestErpStubMethodsGone = _TestErpStubMethodsGone


__all__ = [
    "TestErpCoreChannelStillWorks",
    "TestErpNoCapability",
    "TestErpStubMethodsGone",
]
