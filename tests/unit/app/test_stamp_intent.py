# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``app._container`` 内部辅助函数单元测试.

覆盖: ``stamp_intent`` (CommandBus 派生 Intent 的 env_id/trace_id 回填).

历史注记: 本文件曾覆盖 ``_safe_discard`` / ``_bg_tasks`` 的异常隔离契约,
该机制 (App 收集 fire-and-forget task 到 set + done_callback 清理) 已随
EventBus 后台 task group 重构删除 -- App.stop() 现在由 ``bus.stop()`` 统一
取消并等待, 不再有 App 级别的 task 集合. 相关测试随之移除.
"""

from __future__ import annotations

from corepkg.contracts.intent import (
    SendTextIntent,
    audit_log,
    send_text,
    stamp_intent,
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_not_none,
)


class _TestStampIntentEmptyToFilled:
    """目标 Intent 的 env_id/trace_id 为空时,回填上游值."""

    @staticmethod
    def test_env_id_empty_filled_from_upstream() -> None:
        intent = SendTextIntent()
        expect_equal(intent.env_id, "")
        expect_equal(intent.trace_id, "")

        stamped = stamp_intent(intent, env_id="env_abc", trace_id="trace_xyz")

        expect_equal(stamped.env_id, "env_abc")
        expect_equal(stamped.trace_id, "trace_xyz")

    @staticmethod
    def test_only_trace_id_empty_filled() -> None:
        intent = SendTextIntent(env_id="existing_env")
        expect_equal(intent.env_id, "existing_env")

        stamped = stamp_intent(intent, env_id="new_env", trace_id="new_trace")

        expect_equal(stamped.env_id, "existing_env", "已存在的 env_id 不应被覆盖")
        expect_equal(stamped.trace_id, "new_trace")

    @staticmethod
    def test_only_env_id_empty_filled() -> None:
        intent = SendTextIntent(trace_id="existing_trace")

        stamped = stamp_intent(intent, env_id="new_env", trace_id="new_trace")

        expect_equal(stamped.env_id, "new_env")
        expect_equal(stamped.trace_id, "existing_trace", "已存在的 trace_id 不应被覆盖")


class _TestStampIntentPreserveExisting:
    """Intent 已有 env_id/trace_id 时, 都不覆盖."""

    @staticmethod
    def test_both_existing_preserved() -> None:
        intent = SendTextIntent(env_id="env_keep", trace_id="trace_keep")

        stamped = stamp_intent(intent, env_id="env_other", trace_id="trace_other")

        expect_equal(stamped.env_id, "env_keep")
        expect_equal(stamped.trace_id, "trace_keep")


class _TestStampIntentEmptyUpstream:
    """上游 trace_id 为空字符串时, 不强行写入."""

    @staticmethod
    def test_empty_trace_id_does_not_overwrite() -> None:
        intent = SendTextIntent(trace_id="kept")

        stamped = stamp_intent(intent, env_id="env_x", trace_id="")

        expect_equal(stamped.trace_id, "kept", "空 trace_id 不应清空已存在的 trace_id")

    @staticmethod
    def test_empty_trace_id_does_not_insert_empty() -> None:
        intent = SendTextIntent()

        stamped = stamp_intent(intent, env_id="env_x", trace_id="")

        expect_equal(stamped.trace_id, "")


class _TestStampIntentNoOp:
    """完全无更新时, 返回原对象 (不要浪费 msgspec.structs.replace)."""

    @staticmethod
    def test_no_update_returns_same_instance() -> None:
        intent = SendTextIntent(env_id="env_a", trace_id="trace_a")

        stamped = stamp_intent(intent, env_id="env_a", trace_id="trace_a")

        expect_is(stamped, intent)


class _TestStampIntentPreservesOtherFields:
    """回填字段不影响其他字段."""

    @staticmethod
    def test_text_target_at_preserved() -> None:
        from corepkg.contracts.envelope import Target

        intent = send_text(
            "hello",
            target=Target(kind="bot", name="user_1"),
            trace_id="t",
            env_id="e",
        )

        stamped = stamp_intent(intent, env_id="different", trace_id="different")

        expect_equal(stamped.text, "hello")
        expect_not_none(stamped.target)
        expect_equal(stamped.target.kind, "bot")
        expect_equal(stamped.target.name, "user_1")

    @staticmethod
    def test_audit_log_intent_stamped() -> None:
        intent = audit_log("order.created", order_id="123")

        stamped = stamp_intent(intent, env_id="env_audit", trace_id="trace_audit")

        expect_equal(stamped.kind, "audit_log")
        expect_equal(stamped.env_id, "env_audit")
        expect_equal(stamped.trace_id, "trace_audit")


class _TestStampIntentFrozen:
    """Intent frozen=True, 回填必须返回新实例, 不能 mutate."""

    @staticmethod
    def test_original_intent_unchanged() -> None:
        intent = SendTextIntent()

        stamp_intent(intent, env_id="env_xx", trace_id="trace_xx")

        expect_equal(intent.env_id, "")
        expect_equal(intent.trace_id, "")


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestStampIntentEmptyToFilled = _TestStampIntentEmptyToFilled
TestStampIntentEmptyUpstream = _TestStampIntentEmptyUpstream
TestStampIntentFrozen = _TestStampIntentFrozen
TestStampIntentNoOp = _TestStampIntentNoOp
TestStampIntentPreserveExisting = _TestStampIntentPreserveExisting
TestStampIntentPreservesOtherFields = _TestStampIntentPreservesOtherFields
