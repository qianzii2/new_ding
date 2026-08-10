# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender + apply_intents 辅助函数单元测试."""

from __future__ import annotations

import pytest

from corepkg._utils import maybe_await as _maybe_await
from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.contracts.intent import send_image, send_text
from corepkg.runtime.sender import (
    Sender,
    SendResult,
    _resolve_targets,
)
from corepkg.runtime._orchestration import _group_intents
from corepkg.runtime._intent_handlers import _kind_specific_kwargs
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_len,
    expect_true,
)


def _env(
    text: str = "hello",
    source_name: str = "bot1",
    reply_to: Target | None = None,
) -> Envelope:
    return Envelope(
        type="test.event",
        text=text,
        source=SourceRef(kind=SourceKind.DINGTALK, name=source_name),
        reply_to=reply_to,
    )


class _TestResolveTargets:
    @staticmethod
    def test_empty_returns_empty() -> None:
        result = _resolve_targets(handler_targets=[], env=_env(), allow_echo=False)
        expect_len(result, 0, "empty handler_targets returns empty")

    @staticmethod
    def test_deduplicates_targets() -> None:
        t1 = Target(kind="bot", name="bot1")
        t2 = Target(kind="bot", name="bot1")
        env = _env(source_name="different_source")
        result = _resolve_targets(handler_targets=[t1, t2], env=env, allow_echo=False)
        expect_len(result, 1, "deduplicates same kind+name")

    @staticmethod
    def test_keeps_different_targets() -> None:
        t1 = Target(kind="bot", name="bot1")
        t2 = Target(kind="erp", name="erp1")
        env = _env(source_name="different_source")
        result = _resolve_targets(handler_targets=[t1, t2], env=env, allow_echo=False)
        expect_len(result, 2, "keeps different kind+name")

    @staticmethod
    def test_filters_echo_when_disabled() -> None:
        t1 = Target(kind="dingtalk", name="bot1")
        env = _env(source_name="bot1")
        result = _resolve_targets(handler_targets=[t1], env=env, allow_echo=False)
        expect_len(result, 0, "echo filtered when disabled")

    @staticmethod
    def test_allows_echo_when_enabled() -> None:
        t1 = Target(kind="dingtalk", name="bot1")
        env = _env(source_name="bot1")
        result = _resolve_targets(handler_targets=[t1], env=env, allow_echo=True)
        expect_len(result, 1, "echo kept when enabled")

    @staticmethod
    def test_adds_reply_to_target() -> None:
        t1 = Target(kind="bot", name="handler_bot")
        reply = Target(kind="erp", name="reply_erp")
        env = _env(source_name="source_bot", reply_to=reply)
        result = _resolve_targets(handler_targets=[t1], env=env, allow_echo=False)
        expect_len(result, 2, "reply_to added to targets")


class _TestKindSpecificKwargs:
    @staticmethod
    def test_bot_with_window() -> None:
        t = Target(kind="bot", name="bot1", window="W1")
        kwargs = _kind_specific_kwargs(t)
        expect_equal(kwargs.get("window"), "W1", "returns window for bot")

    @staticmethod
    def test_erp_with_message_type() -> None:
        t = Target(kind="erp", name="erp1", message_type="custom")
        kwargs = _kind_specific_kwargs(t)
        expect_equal(kwargs.get("message_type"), "custom", "returns message_type for erp")

    @staticmethod
    def test_none_target_returns_empty() -> None:
        kwargs = _kind_specific_kwargs(None)
        expect_equal(kwargs, {}, "none target returns empty dict")


class _TestMaybeAwait:
    @staticmethod
    @pytest.mark.asyncio
    async def test_await_awaitable() -> None:
        def coro() -> int:
            return 42

        result = await _maybe_await(coro())
        expect_equal(result, 42, "awaited coroutine returns value")

    @staticmethod
    @pytest.mark.asyncio
    async def test_await_non_awaitable() -> None:
        result = await _maybe_await(42)
        expect_equal(result, 42, "non-awaitable returned as-is")


class _TestSendResult:
    @staticmethod
    def test_send_result_merge() -> None:
        r1 = SendResult(succeeded=2, failed=1)
        r2 = SendResult(succeeded=3, failed=0)
        merged = r1.merge(r2)
        expect_equal(merged.succeeded, 5, "succeeded counts summed")
        expect_equal(merged.failed, 1, "failed counts summed")

    @staticmethod
    def test_send_result_merge_combines_errors() -> None:
        r1 = SendResult(errors={"a": "err1"})
        r2 = SendResult(errors={"b": "err2"})
        merged = r1.merge(r2)
        expect_true("a" in merged.errors, "first error key present")
        expect_true("b" in merged.errors, "second error key present")

    @staticmethod
    def test_send_result_empty_merge() -> None:
        r1 = SendResult(succeeded=1)
        r2 = SendResult()
        merged = r1.merge(r2)
        expect_equal(merged.succeeded, 1, "succeeded preserved")


class _TestGroupIntents:
    @staticmethod
    def test_empty_intents_returns_empty() -> None:
        result = _group_intents([], default_targets=[])
        expect_equal(result, {}, "empty intents returns empty dict")

    @staticmethod
    def test_groups_by_kind_and_target() -> None:
        t1 = Target(kind="bot", name="bot1")
        i1 = send_text("hello", target=t1)
        i2 = send_text("world", target=t1)
        i3 = send_image("img.jpg", target=t1)
        result = _group_intents([i1, i2, i3], default_targets=[])
        expect_len(result, 2, "2 groups (send_text, send_image)")
        expect_len(result["send_text", ("bot", "bot1")], 2, "send_text has 2 intents")

    @staticmethod
    def test_uses_default_target_when_none() -> None:
        default = Target(kind="bot", name="default_bot")
        intent = send_text("hello")
        result = _group_intents([intent], default_targets=[default])
        expect_len(result, 1, "one group created")
        expect_equal(next(iter(result.keys()))[1], ("bot", "default_bot"), "uses default target")


class _TestSenderBasics:
    @staticmethod
    def test_sender_records_intent() -> None:
        t1 = Target(kind="bot", name="bot1")
        env = _env()
        sender = Sender(handler_targets=[t1], env=env, peers=None)
        sender._record(send_text("hello", target=t1))
        intents = sender.intents()
        expect_len(intents, 1, "one intent recorded")

    @staticmethod
    def test_sender_targets_property() -> None:
        t1 = Target(kind="bot", name="target_bot")
        env = _env(source_name="different_source")
        sender = Sender(handler_targets=[t1], env=env, peers=None)
        expect_len(sender.targets, 1, "targets property returns targets")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestResolveTargets = _TestResolveTargets
TestKindSpecificKwargs = _TestKindSpecificKwargs
TestMaybeAwait = _TestMaybeAwait
TestSendResult = _TestSendResult
TestGroupIntents = _TestGroupIntents
TestSenderBasics = _TestSenderBasics
