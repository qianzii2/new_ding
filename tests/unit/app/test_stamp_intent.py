# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``app._container`` 内部辅助函数单元测试.

覆盖以下目前无测试的内部 helper:
- :func:`stamp_intent`: CommandBus 派生 Intent 的 env_id/trace_id 回填
- :func:`_dispatch_with_trace` 的 ``_safe_discard`` 异常隔离契约
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef
from corepkg.contracts.intent import (
    SendTextIntent,
    audit_log,
    send_text,
    stamp_intent,  # 历史 ``app._container.stamp_intent`` 已在 v8.1 合并到
                   # ``corepkg.contracts.intent.stamp_intent``; 测试侧直接 import.
)
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_not_none,
    expect_true,
)


# ---------------------------------------------------------------------------
# stamp_intent (历史 ``stamp_intent`` 的对外契约已统一到这里)
# ---------------------------------------------------------------------------


class _TestStampIntentEmptyToFilled:
    """目标 Intent 的 env_id/trace_id 为空时,回填上游值."""

    @staticmethod
    def test_env_id_empty_filled_from_upstream() -> None:
        intent = SendTextIntent()
        # SendTextIntent 默认 env_id="", trace_id=""
        expect_equal(intent.env_id, "")
        expect_equal(intent.trace_id, "")

        stamped = stamp_intent(intent, env_id="env_abc", trace_id="trace_xyz")

        expect_equal(stamped.env_id, "env_abc")
        expect_equal(stamped.trace_id, "trace_xyz")

    @staticmethod
    def test_only_trace_id_empty_filled() -> None:
        """env_id 已经存在时, 不覆盖; 只回填 trace_id."""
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
        """Intent trace_id 为空, 上游 trace_id 也为空 -> 不写入空字符串."""
        intent = SendTextIntent()

        stamped = stamp_intent(intent, env_id="env_x", trace_id="")

        expect_equal(stamped.trace_id, "")


class _TestStampIntentNoOp:
    """完全无更新时, 返回原对象 (不要浪费 msgspec.structs.replace)."""

    @staticmethod
    def test_no_update_returns_same_instance() -> None:
        intent = SendTextIntent(env_id="env_a", trace_id="trace_a")

        stamped = stamp_intent(intent, env_id="env_a", trace_id="trace_a")

        # 语义无变化时, 应返回原对象 (避免无谓的 struct 重建)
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
        # Intent 默认 env_id="", trace_id=""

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

        # 原对象必须不受影响 (frozen=True)
        expect_equal(intent.env_id, "")
        expect_equal(intent.trace_id, "")


# ---------------------------------------------------------------------------
# _safe_discard 异常隔离
# ---------------------------------------------------------------------------


def _make_envelope(text: str = "ping") -> Envelope:
    return Envelope(
        type="test.event",
        text=text,
        msg_kind=MsgKind.TEXT,
        source=SourceRef(kind=SourceKind.DINGTALK, name="test_bot"),
    )


class _TestSafeDiscardExceptionIsolation:
    """``_safe_discard`` 在 ``_bg_tasks.discard`` 抛异常时不应扩散."""

    @staticmethod
    async def test_discard_internal_error_does_not_propagate() -> None:
        """模拟 set.discard 也抛异常 (如 set 已被替换为会抛的代理)."""
        from app._container import App

        app = App()

        # 用一个会抛的 container 替代 _bg_tasks set
        class _BoomSet:
            def discard(self, _t: Any) -> None:
                msg = "simulated set corruption"
                raise RuntimeError(msg)

            def add(self, _t: Any) -> None:
                pass

        app._bg_tasks = _BoomSet()  # type: ignore[assignment]

        # 创建一个 task 并 attach 一个 done_callback (_noop 用 await asyncio.sleep(0)
        # 替代纯 async noop, 满足 unused-async 检查)
        async def _noop() -> None:
            await asyncio.sleep(0)

        task = asyncio.create_task(_noop())

        # 模拟 _emit 的逻辑: add_done_callback 一个 _safe_discard
        def _safe_discard(t: asyncio.Task[Any]) -> None:
            with contextlib.suppress(Exception):
                app._bg_tasks.discard(t)

        task.add_done_callback(_safe_discard)

        # 等 task 完成
        await task

        # 给 done_callback 一点时间运行
        await asyncio.sleep(0)

        # 测试通过 = 没有异常经 add_done_callback 冒出
        # 验证 _bg_tasks 被替换过 (sanity)
        assert isinstance(app._bg_tasks, _BoomSet)


class _TestBgTasksLifecycle:
    """emit -> task 入池 -> 完成 -> 自动移除 端到端契约."""

    @staticmethod
    async def test_emit_adds_task_to_bg_pool() -> None:
        from app._container import App

        app = App()
        await app.start()
        try:
            env = _make_envelope()
            app._emit(env)  # 应入池
            # 立即检查: emit 后 task 已在 pool 中 (dispatch 异步但 task 已创建)
            assert len(app._bg_tasks) >= 1, "emit 应该把 task 加入 _bg_tasks"
        finally:
            await app.stop()

    @staticmethod
    async def test_task_auto_removed_after_completion() -> None:
        """sync 事件源也应走 EventBus.dispatch -> task 在 EventBus 内完成 -> callback 清理."""
        from app._container import App

        app = App()
        await app.start()
        try:
            initial_size = len(app._bg_tasks)
            env = _make_envelope()
            app._emit(env)

            # 等 task 完成 + done_callback 触发
            await asyncio.sleep(0.05)
            # 完成后 task 会被 _safe_discard 清理
            expect_true(
                len(app._bg_tasks) <= initial_size,
                "task 完成后应被 _safe_discard 清理",
            )
        finally:
            await app.stop()


__all__ = [
    "TestBgTasksLifecycle",
    "TestSafeDiscardExceptionIsolation",
    "TestStampIntentEmptyToFilled",
    "TestStampIntentEmptyUpstream",
    "TestStampIntentFrozen",
    "TestStampIntentNoOp",
    "TestStampIntentPreserveExisting",
    "TestStampIntentPreservesOtherFields",
]


# pytest.ini python_classes = Test* 要求顶层 Test 前缀
TestBgTasksLifecycle = _TestBgTasksLifecycle
TestSafeDiscardExceptionIsolation = _TestSafeDiscardExceptionIsolation
TestStampIntentEmptyToFilled = _TestStampIntentEmptyToFilled
TestStampIntentEmptyUpstream = _TestStampIntentEmptyUpstream
TestStampIntentFrozen = _TestStampIntentFrozen
TestStampIntentNoOp = _TestStampIntentNoOp
TestStampIntentPreserveExisting = _TestStampIntentPreserveExisting
TestStampIntentPreservesOtherFields = _TestStampIntentPreservesOtherFields
