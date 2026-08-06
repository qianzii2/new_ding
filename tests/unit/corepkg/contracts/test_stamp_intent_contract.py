# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``corepkg.contracts.intent.stamp_intent`` 单元测试.

stamp_intent 是 ``app._container._stamp_intent`` 与 ``corepkg.runtime.matching.HandlerGroup._stamp``
共同依赖的真实实现. v8.1 起 ``app._container._stamp_intent`` 已合并到这里,
``HandlerGroup._stamp`` 仅多支持 ``fallback_target``, 由这个测试单独覆盖.
"""

from __future__ import annotations

from corepkg.contracts.envelope import Target
from corepkg.contracts.intent import (
    AuditLogIntent,
    Intent,
    SendTextIntent,
    stamp_intent,
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_none,
    expect_not_none,
)

# ---------------------------------------------------------------------------
# 基础字段回填
# ---------------------------------------------------------------------------


class _TestStampIntentFillsEmpty:
    """env_id / trace_id 为空时回填."""

    @staticmethod
    def test_both_empty_filled() -> None:
        intent = SendTextIntent()
        stamped = stamp_intent(intent, env_id="env_a", trace_id="trace_a")
        expect_equal(stamped.env_id, "env_a")
        expect_equal(stamped.trace_id, "trace_a")


class _TestStampIntentPreservesExisting:
    """Intent 已有值不覆盖."""

    @staticmethod
    def test_both_existing_preserved() -> None:
        intent = SendTextIntent(env_id="env_keep", trace_id="trace_keep")
        stamped = stamp_intent(intent, env_id="env_other", trace_id="trace_other")
        expect_equal(stamped.env_id, "env_keep")
        expect_equal(stamped.trace_id, "trace_keep")


class _TestStampIntentEmptyUpstream:
    """上游参数为空时, 不强行写入空字符串."""

    @staticmethod
    def test_empty_env_id_does_not_overwrite_existing_trace() -> None:
        """上游 env_id 为空, Intent.trace_id 已存在 -> 两者都不被改."""
        intent = SendTextIntent(trace_id="kept")
        stamped = stamp_intent(intent, env_id="", trace_id="trace_new")
        expect_equal(stamped.env_id, "")
        expect_equal(stamped.trace_id, "kept", "已存在的 trace_id 不应被覆盖")

    @staticmethod
    def test_empty_trace_id_does_not_overwrite_existing_env() -> None:
        """上游 trace_id 为空, Intent.env_id 已存在 -> 两者都不被改."""
        intent = SendTextIntent(env_id="env_kept")
        stamped = stamp_intent(intent, env_id="env_new", trace_id="")
        expect_equal(stamped.env_id, "env_kept", "已存在的 env_id 不应被覆盖")
        expect_equal(stamped.trace_id, "")


# ---------------------------------------------------------------------------
# fallback_target: spec.send_to 兜底
# ---------------------------------------------------------------------------


class _TestStampIntentFallbackTarget:
    """Intent.target 为 None 时, 按 fallback_target 兜底."""

    @staticmethod
    def test_fallback_target_applied_when_target_none() -> None:
        intent = SendTextIntent()  # 默认 target=None
        expect_none(intent.target)
        fallback = Target(kind="bot", name="default_peer")
        stamped = stamp_intent(intent, fallback_target=fallback)
        expect_not_none(stamped.target)
        expect_equal(stamped.target.kind, "bot")
        expect_equal(stamped.target.name, "default_peer")

    @staticmethod
    def test_fallback_target_ignored_when_target_set() -> None:
        """Intent.target 已有值时, fallback 不覆盖."""
        existing = Target(kind="erp", name="erp_keep")
        intent = SendTextIntent(target=existing)
        fallback = Target(kind="bot", name="different_peer")
        stamped = stamp_intent(intent, fallback_target=fallback)
        expect_not_none(stamped.target)
        expect_equal(stamped.target.kind, "erp")
        expect_equal(stamped.target.name, "erp_keep")

    @staticmethod
    def test_no_fallback_target_keeps_none() -> None:
        intent = SendTextIntent()
        stamped = stamp_intent(intent)  # 不传 fallback_target
        expect_none(stamped.target)


# ---------------------------------------------------------------------------
# 通用语义: 返回原对象, 不变, 不变时
# ---------------------------------------------------------------------------


class _TestStampIntentNoOp:
    """完全没有更新时, 返回原对象 (避免无谓的 msgspec.structs.replace)."""

    @staticmethod
    def test_no_update_returns_same_instance() -> None:
        intent = SendTextIntent(env_id="env_a", trace_id="trace_a")
        stamped = stamp_intent(intent, env_id="env_a", trace_id="trace_a")
        expect_is(stamped, intent)

    @staticmethod
    def test_no_update_with_fallback_when_target_set() -> None:
        existing = Target(kind="bot", name="keep")
        intent = SendTextIntent(env_id="e", trace_id="t", target=existing)
        stamped = stamp_intent(
            intent,
            env_id="e",
            trace_id="t",
            fallback_target=Target(kind="bot", name="unused"),
        )
        # target 已设, fallback 不动, env_id/trace_id 无变化 -> 返回原对象
        expect_is(stamped, intent)


# ---------------------------------------------------------------------------
# 保持 Intent 不可变性
# ---------------------------------------------------------------------------


class _TestStampIntentImmutability:
    """frozen=True Intent, 回填必须返回新实例, 不 mutate 原对象."""

    @staticmethod
    def test_original_intent_unchanged() -> None:
        intent = SendTextIntent()
        stamp_intent(
            intent,
            env_id="env_xx",
            trace_id="trace_xx",
            fallback_target=Target(kind="bot", name="default"),
        )
        expect_equal(intent.env_id, "")
        expect_equal(intent.trace_id, "")
        expect_none(intent.target)


# ---------------------------------------------------------------------------
# 跨 Intent 类型一致性
# ---------------------------------------------------------------------------


class _TestStampIntentWorksOnAllSubtypes:
    """回填对所有 Intent 子类都能工作 (AuditLogIntent / RememberIntent / etc)."""

    @staticmethod
    def test_audit_log_intent_stamped() -> None:
        intent = AuditLogIntent(payload={"action": "test"})
        stamped = stamp_intent(intent, env_id="env_x", trace_id="trace_x")
        expect_equal(stamped.kind, "audit_log")
        expect_equal(stamped.env_id, "env_x")
        expect_equal(stamped.trace_id, "trace_x")
        expect_equal(stamped.payload["action"], "test")

    @staticmethod
    def test_base_intent_union_stamped() -> None:
        """Intent 基类 (TypedDict-style payload) 也能被 stamp_intent 处理."""
        intent = Intent(kind="remember")  # type: ignore[arg-type]
        stamped = stamp_intent(intent, env_id="env_b", trace_id="trace_b")
        expect_equal(stamped.env_id, "env_b")
        expect_equal(stamped.trace_id, "trace_b")


__all__ = [
    "TestStampIntentEmptyUpstream",
    "TestStampIntentFallbackTarget",
    "TestStampIntentFillsEmpty",
    "TestStampIntentImmutability",
    "TestStampIntentNoOp",
    "TestStampIntentPreservesExisting",
    "TestStampIntentWorksOnAllSubtypes",
]


TestStampIntentEmptyUpstream = _TestStampIntentEmptyUpstream
TestStampIntentFallbackTarget = _TestStampIntentFallbackTarget
TestStampIntentFillsEmpty = _TestStampIntentFillsEmpty
TestStampIntentImmutability = _TestStampIntentImmutability
TestStampIntentNoOp = _TestStampIntentNoOp
TestStampIntentPreservesExisting = _TestStampIntentPreservesExisting
TestStampIntentWorksOnAllSubtypes = _TestStampIntentWorksOnAllSubtypes
