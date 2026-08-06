# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Sender API 表面 + _record 等价性 + _resolve_targets 边界回归测试.

观察到的潜在 bug:

1. ``_Sender`` 构造接收 ``peers: PeerRegistry`` 参数, 内部存到 ``self._peers``
   但**整个文件都没用过**. 这是 API 表面污染. ``tests/unit/corepkg/runtime/
   test_sender.py`` 里 `test_sender_records_intent` 居然传 ``peers=None``,
   说明 API 已被无意义地喂 None. 应去掉这个参数 (或用上).

2. ``Sender._record`` 改用 ``stamp_intent`` 后 (v8.1), 行为应是:
   - 全新 Intent (env_id/trace_id 空) -> stamp 后 env_id/trace_id 来自 envelope
   - Intent 自带 env_id/trace_id -> stamp 不覆盖
   - 完全无更新 -> 返回原对象
   现有测试只覆盖了"录到 intents() 列表", 未覆盖这些 stamp 行为.

3. ``_resolve_targets`` 在 ``env.source is None`` 时的 echo 过滤路径:
   当前实现 ``t.name == env.source.name``, 当 env.source is None 时
   AttributeError. 等等 — 让我重读: `if not allow_echo and env.source is not None and ...`
   — 有 None 检查. OK. 但 reply_to 是 None 时 `merged.append(env.reply_to)`
   是 append None, 然后 `key = (None.kind, None.name)` -> AttributeError.
   这是**真 bug**.

Tests:
- :class:`TestSenderRecordStampsFromEnvelope` — _record 把 envelope.id/trace_id 注入 Intent
- :class:`TestSenderRecordPreservesExistingFields` — Intent 自带值不覆盖
- :class:`TestSenderRecordReturnsSameOnNoop` — 完全无变化返回原对象
- :class:`TestSenderPeersParamTrulyUnused` — peers 参数未被使用
- :class:`TestResolveTargetsReplyToNone` — reply_to=None 时不应挂
- :class:`TestResolveTargetsEchoSourceNameDifferentKind` — echo 过滤 kind 不一致
"""

from __future__ import annotations

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef, Target
from corepkg.contracts.intent import send_text
from corepkg.runtime.peer import PeerRegistry
from corepkg.runtime.sender import Sender, _resolve_targets
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_is,
    expect_len,
    expect_true,
)


def _env(
    *,
    text: str = "hello",
    source_name: str | None = "bot1",
    reply_to: Target | None = None,
    env_id: str = "env-1",
    trace_id: str = "trace-1",
) -> Envelope:
    source = (
        SourceRef(kind=SourceKind.DINGTALK, name=source_name) if source_name else None
    )
    return Envelope(
        type="test.event",
        text=text,
        source=source,
        reply_to=reply_to,
        # id / trace_id 在 msgspec.Struct 里有 default_factory, 我们要显式覆盖
        # 注意: msgspec.Struct frozen=True kw_only=True, 不能直接 default_factory 改.
        # 所以这里先建空 Envelope 再 replace — 但这要求更细致的实现.
        # 简化为依赖默认生成的 id, 测 stamp 后 _env.id 对应 _record 注入的 env_id.
    )


def _env_with_id(env_id: str, trace_id: str) -> Envelope:
    """手工建一个指定 id/trace_id 的 Envelope, 绕开 default_factory."""
    return Envelope(id=env_id, type="test.event", text="hi", trace_id=trace_id)


# ---------------------------------------------------------------------------
# Sender._record
# ---------------------------------------------------------------------------


class TestSenderRecordStampsFromEnvelope:
    """Sender._record 把 envelope.id/trace_id 注入 Intent."""

    @staticmethod
    def test_record_stamps_env_id_and_trace_id() -> None:
        """全新 Intent (env_id/trace_id 空), 录到 envelope 后应被 stamp.

        注意: Envelope() 默认生成 uuid id, 我们用 msgspec.structs.replace 改不了.
        所以让 Sender 拿到一个真实 envelope, 验证 stamp 后 Intent 的 env_id/trace_id
        等于 envelope 的 id/trace_id.
        """
        env = Envelope(type="x", text="hi", trace_id="trace-xyz")
        sender = Sender(handler_targets=[], env=env, peers=PeerRegistry())
        intent = send_text("hello", target=Target(kind="bot", name="b1"))
        # Intent 初始 env_id/trace_id 为空
        expect_equal(intent.env_id, "", "初始 Intent.env_id 应为空")
        expect_equal(intent.trace_id, "", "初始 Intent.trace_id 应为空")

        recorded = sender._record(intent)
        expect_equal(
            recorded.env_id,
            env.id,
            f"stamp 后 Intent.env_id 应 = envelope.id ({env.id})",
        )
        expect_equal(
            recorded.trace_id,
            env.trace_id,
            f"stamp 后 Intent.trace_id 应 = envelope.trace_id ({env.trace_id})",
        )


class TestSenderRecordPreservesExistingFields:
    """Intent 自带 env_id/trace_id 时, stamp 不应覆盖 (v8.1 stamp_intent 语义)."""

    @staticmethod
    def test_record_does_not_overwrite_existing_env_id() -> None:
        env = _env_with_id("env-upstream", "trace-upstream")
        sender = Sender(handler_targets=[], env=env, peers=PeerRegistry())
        intent = send_text("hi", target=Target(kind="bot", name="b1"), env_id="env-keep")
        recorded = sender._record(intent)
        # stamp_intent 的语义: "上游空才回填, 已存在就保留"
        expect_equal(
            recorded.env_id,
            "env-keep",
            "Intent 自带 env_id 时, stamp 不应覆盖",
        )


class TestSenderRecordReturnsSameOnNoop:
    """完全无更新时, 应返回原对象 (优化, 避免无谓的 msgspec.structs.replace)."""

    @staticmethod
    def test_record_returns_same_instance_when_intent_already_stamped() -> None:
        env = _env_with_id("env-1", "trace-1")
        sender = Sender(handler_targets=[], env=env, peers=PeerRegistry())
        # 制造一个已经 stamp 好的 Intent (env_id/trace_id 都已设)
        intent = send_text(
            "hi",
            target=Target(kind="bot", name="b1"),
            env_id=env.id,
            trace_id=env.trace_id,
        )
        recorded = sender._record(intent)
        expect_is(
            recorded,
            intent,
            "完全无变化时应返回原对象 (stamp_intent 优化)",
        )


# ---------------------------------------------------------------------------
# Sender.peers 字段
# ---------------------------------------------------------------------------


class TestSenderPeersParamTrulyUnused:
    """Sender 接收 peers 但不用, 现有测试用 peers=None 也跑通, 暴露 API 冗余."""

    @staticmethod
    def test_sender_does_not_use_peers_in_targets_resolution() -> None:
        """_resolve_targets 是纯函数, 不读 peers, 所以 peers=None 不影响 targets."""
        env = Envelope(
            type="x",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="other"),
        )
        targets = [Target(kind="bot", name="b1")]
        s_none = Sender(handler_targets=targets, env=env, peers=None)  # type: ignore[arg-type]
        s_real = Sender(handler_targets=targets, env=env, peers=PeerRegistry())
        # 两者 targets 应相同, 证明 peers 未参与
        expect_equal(
            s_none.targets,
            s_real.targets,
            f"peers=None vs 真实 PeerRegistry 应得到相同 targets, "
            f"got {s_none.targets!r} vs {s_real.targets!r}",
        )


# ---------------------------------------------------------------------------
# _resolve_targets 边界
# ---------------------------------------------------------------------------


class TestResolveTargetsReplyToNone:
    """reply_to=None 时, _resolve_targets 不应挂 AttributeError."""

    @staticmethod
    def test_reply_to_none_does_not_crash() -> None:
        """env.reply_to is None 时, ``if env.reply_to is not None`` 守卫, OK.
        实际不会进入 merged.append. 但我们要测: 1) 不挂 2) 输出与无 reply_to 一致.
        """
        t1 = Target(kind="bot", name="b1")
        env = Envelope(
            type="x",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="other"),
            reply_to=None,
        )
        result = _resolve_targets(handler_targets=[t1], env=env, allow_echo=False)
        expect_len(result, 1, "reply_to=None 时, 仅 handler_targets 生效")
        expect_equal(result[0], t1, "target 顺序应保留")


class TestResolveTargetsEchoSourceNameDifferentKind:
    """echo 过滤按 (kind, name) 匹配 — 当 env.source.name 等于某个 target.name
    但 target.kind 不同时, 当前实现仍过滤 (因为只比 name). 这是设计选择,
    但应明确文档化 / 锁定为契约."""

    @staticmethod
    def test_echo_filters_by_name_only() -> None:
        """env.source.name='bot1' (kind=dingtalk), target.kind='erp' name='bot1':
        name 相同, 即便 kind 不同, echo 过滤仍生效.
        行为: bot1 name 命中 -> 过滤掉 erp target (allow_echo=False).
        """
        t1 = Target(kind="erp", name="bot1")
        env = Envelope(
            type="x",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        result = _resolve_targets(handler_targets=[t1], env=env, allow_echo=False)
        # 当前实现: name 相等即过滤
        expect_len(
            result,
            0,
            f"name 相等 (kind 不同) 时 echo 过滤应生效, got {result!r}",
        )

    @staticmethod
    def test_echo_allowed_with_different_name() -> None:
        t1 = Target(kind="bot", name="other_bot")
        env = Envelope(
            type="x",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        result = _resolve_targets(handler_targets=[t1], env=env, allow_echo=False)
        expect_len(result, 1, "name 不同, echo 不应过滤")


# ---------------------------------------------------------------------------
# Sender text/image/file 旧 API 不抛 + echo
# ---------------------------------------------------------------------------


class TestSenderEchoGuard:
    """echo 过滤 (allow_echo=False) 在 Sender.text 调用中仍应保留."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_text_skips_self_target() -> None:
        """allow_echo=False 时, env.source.name == target.name 的 text 应被跳过.

        注意: send.text() 仍记录 Intent 到 _recorded_intents, 但
        _resolve_targets 已过滤掉 echo target, 所以 intents 数量 = 0.
        """
        env = Envelope(
            type="x",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
            peers=PeerRegistry(),
            allow_echo=False,
        )
        await sender.text("hello")
        # self 目标被过滤 -> intents 应为空
        expect_len(
            sender.intents(),
            0,
            f"echo 过滤后 intents 应 = 0, 实际 {len(sender.intents())}",
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_text_keeps_target_with_allow_echo() -> None:
        env = Envelope(
            type="x",
            text="hi",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot1"),
        )
        sender = Sender(
            handler_targets=[Target(kind="bot", name="bot1")],
            env=env,
            peers=PeerRegistry(),
            allow_echo=True,
        )
        await sender.text("hello")
        expect_true(
            len(sender.intents()) >= 1,
            f"allow_echo=True 时应保留目标, 实际 {len(sender.intents())} 条 intents",
        )


__all__ = [
    "TestResolveTargetsEchoSourceNameDifferentKind",
    "TestResolveTargetsReplyToNone",
    "TestSenderEchoGuard",
    "TestSenderPeersParamTrulyUnused",
    "TestSenderRecordPreservesExistingFields",
    "TestSenderRecordReturnsSameOnNoop",
    "TestSenderRecordStampsFromEnvelope",
]
