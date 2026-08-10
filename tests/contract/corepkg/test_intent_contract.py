# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Intent 的 Literal 集合边界检查.

确认:
- IntentKind 集合完整(源码契约 6 种)
- 工厂函数返回的 kind 全部落在 IntentKind 集合内

属于 contract 目录的 corepkg 子目录——按被测代码模块划分,镜像 unit/core/contracts/。
"""

from __future__ import annotations

import typing

import pytest

from corepkg.contracts.intent import (
    IntentKind,
    audit_log,
    raise_command,
    remember,
    send_file,
    send_image,
    send_text,
)
from tests.contract.asserts import expect_equal, expect_in

pytestmark = pytest.mark.contract


class TestIntentKindLiteralSet:
    # A.1 重构后 IntentKind 包含全部 33 种 Intent 类型
    EXPECTED = frozenset({
        "send_text",
        "send_image",
        "send_file",
        "send_card",
        "send_ding",
        "send_ding_message",
        "recall_message",
        "recall_ding",
        "update_card",
        "close_card",
        "download_file",
        "query_read_status",
        "query_ding_read_status",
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
        "streaming_update_card",
        "register_card_callback",
        "create_and_deliver_card",
        "list_card_templates",
        "get_card_template",
        "audit_log",
        "remember",
        "raise_command",
    })

    @staticmethod
    def test_intent_kind_literal_set_complete() -> None:
        args = typing.get_args(IntentKind)
        expect_equal(
            set(args),
            set(TestIntentKindLiteralSet.EXPECTED),
            "IntentKind 字面量集合必须与 33 种 Intent 类型一致",
        )

    @staticmethod
    def test_factory_kinds_all_in_literal_set() -> None:
        allowed = set(typing.get_args(IntentKind))
        # 全部工厂函数调用,kind 字段必须落在 allowed 内
        intents = [
            send_text("hi"),
            send_image("url"),
            send_file("url"),
            audit_log("event"),
            remember("k", 1),
            raise_command(cmd={"k": "v"}),
        ]
        for i in intents:
            expect_in(i.kind, allowed, f"{i.kind!r} 应在 IntentKind 字面量集合 {allowed} 中")


__all__ = ["TestIntentKindLiteralSet"]
