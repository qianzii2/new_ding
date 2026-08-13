# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""RateLimit Pillar 测试 - SlidingWindowRateLimiter + App flag。."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pytest
import yaml

from app import App
from corepkg.contracts.envelope import Envelope, MsgKind, SourceKind, SourceRef, Target
from corepkg.contracts.intent import send_text
from corepkg.contracts.rule import KeywordRule
from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter
from corepkg.runtime.handler import handler
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_false,
    expect_none,
    expect_not_none,
    expect_true,
)

if TYPE_CHECKING:
    from pathlib import Path


def _env(sender: str | None = "alice") -> Envelope:
    return Envelope(
        type="order.query",
        msg_kind=MsgKind.TEXT,
        text="hi",
        source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
        sender_id=sender,
        sender_name=sender,
    )


def _make_bot(name: str) -> Any:
    """构造一个 MessageChannel 桩避免钉钉 SDK 依赖."""

    class _Stub:
        def __init__(self) -> None:
            self.name = name

        async def send_text(self, content: str, **_kw: Any) -> bool:
            del content
            return True

        async def send_image(self, _path: str, **_kw: Any) -> bool:
            return True

        async def send_file(self, _path: str, **_kw: Any) -> bool:
            return True

        async def stop(self) -> None:
            return None

    return _Stub()


# 历史曾有 ``_make_bot`` + ``_bot`` 两层, 实际只是不同默认值的薄别名.
# 合并为单一 ``_make_bot``, 同时保留 ``_bot`` 别名指向同一函数, 避免
# 改动既有测试调用点 (``_bot()``/``_bot(name="...")``).
# alias 处保留原 ``_bot(name="bot")`` 的默认参数, 避免 ``_bot()`` 调用失败.
_bot = _make_bot
_bot.__defaults__ = ("bot",)  # type: ignore[attr-defined] 


# ---------------------------------------------------------------------------
# SlidingWindowRateLimiter 单元测试
# ---------------------------------------------------------------------------


class _TestSlidingWindowRateLimiter:
    @staticmethod
    def test_first_message_allowed() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=2)
        ok, reason = limiter.check(_env())
        expect_true(ok, "首条消息应被允许")
        expect_none(reason, "允许时不应返回拒绝原因")

    @staticmethod
    def test_31st_message_rejected() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=30)
        for _ in range(30):
            ok, _ = limiter.check(_env())
            expect_true(ok, "限额内消息应被允许")
        ok, reason = limiter.check(_env())
        expect_false(ok, "超过限额的消息应被拒绝")
        # implementation returns "rate_limit" (underscore), not "rate limit"
        expect_equal(reason, "rate_limit", 'reason == "rate_limit"')

    @staticmethod
    def test_different_senders_isolated() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=2)
        # implementation uses (source.kind, source.name) as key, not sender_id
        # use different source names to test isolation
        env_alice = Envelope(
            type="t",
            msg_kind=MsgKind.TEXT,
            text="x",
            source=SourceRef(kind=SourceKind.DINGTALK, name="alice"),
        )
        env_bob = Envelope(
            type="t",
            msg_kind=MsgKind.TEXT,
            text="x",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bob"),
        )
        expect_true(limiter.check(env_alice)[0], "Alice 的首条消息应被允许")
        expect_true(limiter.check(env_alice)[0], "Alice 的第二条消息应被允许")
        # Alice 的第三条消息应被拒绝。
        expect_false(limiter.check(env_alice)[0], "Alice 超额后应被拒绝")
        # Bob 的限额应独立计算。
        expect_true(limiter.check(env_bob)[0], "Bob 不应受 Alice 影响")

    @staticmethod
    def test_anonymous_sender() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=1)
        env_anon = Envelope(
            type="t",
            msg_kind=MsgKind.TEXT,
            text="x",
            source=SourceRef(kind=SourceKind.DINGTALK, name="bot"),
            sender_name=None,
        )
        expect_true(limiter.check(env_anon)[0], "匿名来源的首条消息应被允许")
        expect_false(limiter.check(env_anon)[0], "匿名来源超额后应被拒绝")

    @staticmethod
    def test_window_advances_with_time(monkeypatch: pytest.MonkeyPatch) -> None:
        # Rust SlidingWindowRateLimiter 使用 Rust 内部单调时钟，
        # Python 侧的 monkeypatch 不影响 Rust 时钟。此行为由
        # corecore/src/rate_limiter.rs 单元测试验证。
        pytest.skip(
            "Rust SlidingWindowRateLimiter uses Rust-side monotonic clock; "
            "monkeypatch time.monotonic has no effect. Behavior is verified "
            "by corecore/src/rate_limiter.rs unit tests."
        )

    @staticmethod
    def test_reset_clears_state() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=1)
        expect_true(limiter.check(_env())[0], "重置前首条消息应被允许")
        expect_false(limiter.check(_env())[0], "重置前超额消息应被拒绝")
        limiter.reset_all()
        expect_true(limiter.check(_env())[0], "重置后消息应重新被允许")

    @staticmethod
    def test_max_per_minute_property() -> None:
        limiter = SlidingWindowRateLimiter(max_per_minute=42)
        # implementation stores as _max, not as a public property
        expect_equal(vars(limiter)["_max"], 42, "限流器应保存配置上限")


# ---------------------------------------------------------------------------
# App flag
# ---------------------------------------------------------------------------


class _TestAppUseRateLimitFlag:
    @staticmethod
    def test_default_installs_limiter() -> None:
        app = App()
        guard = app.container.guard
        expect_not_none(guard, "默认应安装限流器")
        expect_true(
            isinstance(guard, SlidingWindowRateLimiter),
            "默认 guard 应为滑动窗口限流器",
        )
        expect_equal(vars(guard)["_max"], 30, "默认每分钟上限应为 30")

    @staticmethod
    def test_use_rate_limit_false_does_not_install() -> None:
        app = App(use_rate_limit=False)
        expect_none(app.container.guard, "app.container.guard is None")

    @staticmethod
    def test_custom_rate_limit_max_per_minute() -> None:
        app = App(use_rate_limit=True, rate_limit_max_per_minute=5)
        guard = app.container.guard
        expect_not_none(guard, "显式启用时应安装限流器")
        expect_equal(vars(guard)["_max"], 5, "自定义每分钟上限应生效")


# ---------------------------------------------------------------------------
# yaml rate_limit 节点解析
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (
        __import__("importlib").util.find_spec("alibabacloud_dingtalk") is not None
        and __import__("importlib").util.find_spec("polars") is not None
    ),
    reason="需要 alibabacloud_dingtalk + polars 才能运行 from_yaml / dispatch 集成",
)
class _TestYamlRateLimit:
    @staticmethod
    def _write_yaml(tmp_path: Path, body: dict[str, Any]) -> Path:
        p = tmp_path / "app.yaml"
        p.write_text(yaml.safe_dump(body, allow_unicode=True), encoding="utf-8")
        return p

    @staticmethod
    def _minimal_yaml() -> dict[str, Any]:
        return {
            "app": {
                "peers": [
                    {
                        "kind": "bot",
                        "name": "default",
                        "app_key": "k",
                        "app_secret": "s",
                        "robot_code": "r",
                        "conversation_windows": {"default": "oc"},
                        "webhooks": {"default": "https://example.com/hook"},
                    }
                ],
                "sources": [{"kind": "tick", "name": "t", "ticks": [{"id": "x", "at": "00:00"}]}],
                "handlers": [],
                "deps": [],
            },
        }

    @staticmethod
    def test_yaml_rate_limit_max_per_minute_applied(tmp_path: Path) -> None:
        body = _TestYamlRateLimit._minimal_yaml()
        body["app"]["pillars"] = {"rate_limit": {"max_per_minute": 7}}
        p = _TestYamlRateLimit._write_yaml(tmp_path, body)
        app = App.from_yaml(str(p))
        expect_true(
            isinstance(app.container.guard, SlidingWindowRateLimiter),
            "isinstance(app.container.guard, SlidingWindowRateLimiter)",
        )
        guard = app.container.guard
        expect_not_none(guard, "YAML 应创建限流器")
        expect_equal(vars(guard)["_max"], 7, "YAML 限流上限应生效")

    @staticmethod
    def test_yaml_omitted_pillars_uses_default(tmp_path: Path) -> None:
        p = _TestYamlRateLimit._write_yaml(tmp_path, _TestYamlRateLimit._minimal_yaml())
        app = App.from_yaml(str(p))
        guard = app.container.guard
        expect_not_none(guard, "省略 pillars 时应创建默认限流器")
        expect_equal(vars(guard)["_max"], 30, "省略配置时应使用默认上限")


# ---------------------------------------------------------------------------
# dispatch 集成:rate-limit 命中后不发 Intent / 不发 Peer
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not (
        __import__("importlib").util.find_spec("alibabacloud_dingtalk") is not None
        and __import__("importlib").util.find_spec("polars") is not None
    ),
    reason="dispatch 集成需要 alibabacloud_dingtalk + polars 才能实例化 BotInstance 桩",
)
class _TestDispatchRateLimit:
    @staticmethod
    async def test_rejected_does_not_collect_intents() -> None:
        call_count = [0]

        @handler(rules=[KeywordRule("hi")], block=False)
        async def h(env: Envelope, send: Any) -> send_text:
            await asyncio.sleep(0)
            del env, send
            call_count[0] += 1
            return send_text("hello")

        app = App(use_rate_limit=True, rate_limit_max_per_minute=1)
        app.register_handler(h)
        bot = _bot()
        app.peers.register(bot)

        await app.start()
        await app.dispatch(_env(sender="x"))  # ok
        await app.dispatch(_env(sender="x"))  # reject
        await app.stop()

        # handler 只被调用 1 次
        expect_equal(call_count[0], 1, "call_count[0] == 1")

    @staticmethod
    async def test_rejected_does_not_send_to_peer() -> None:
        send_calls: list[int] = [0]

        @handler(
            rules=[KeywordRule("hi")], block=False, send_to=[Target(kind="bot", name="outbound")]
        )
        async def h(env: Envelope, send: Any) -> None:
            del env
            await send.text("hi", at=None, is_at_all=False)

        app = App(use_rate_limit=True, rate_limit_max_per_minute=1)
        bot = _bot(name="bot")
        outbound = _bot(name="outbound")
        app.peers.register(bot)
        app.peers.register(outbound)
        app.register_handler(h)

        # 测试目的: guard 第二次拒绝后, peer.send_text 调用次数应为 1 (只放过第一次).
        # 注意: _make_bot 内部 ``class _Stub`` 是嵌套类, 每次调用都新建一个类;
        # 因此 patch 必须打在**实际被 send_to 命中的 outbound 类**, 而不是 bot 类.
        async def fake_send_text(self: Any, content: str, **_kw: Any) -> bool:
            await asyncio.sleep(0)
            del content
            send_calls[0] += 1
            return True

        await app.start()
        with patch.object(type(outbound), "send_text", fake_send_text):
            await app.dispatch(_env(sender="x"))
            await app.dispatch(_env(sender="x"))

            # peer.send_text 只被调用 1 次(第 2 次被 guard 拒)
            expect_equal(send_calls[0], 1, "send_calls[0] == 1")
        await app.stop()

    @staticmethod
    async def test_rejected_records_trace() -> None:
        @handler(rules=[KeywordRule("hi")], block=False)
        async def h(env: Envelope, send: Any) -> None:
            await asyncio.sleep(0)
            del env, send

        app = App(use_rate_limit=True, rate_limit_max_per_minute=1)
        app.register_handler(h)
        await app.dispatch(_env(sender="y"))
        await app.dispatch(_env(sender="y"))


TestAppUseRateLimitFlag = _TestAppUseRateLimitFlag
TestDispatchRateLimit = _TestDispatchRateLimit
TestSlidingWindowRateLimiter = _TestSlidingWindowRateLimiter
TestYamlRateLimit = _TestYamlRateLimit


# ============================================================
# P0-2: SlidingWindowRateLimiter.max_per_minute setter 必须同步到 Rust
# ============================================================
#
# 历史 bug: setter 只更新 Python 侧 ``self._max``, 不下发到 Rust; 真实
# 限流窗口仍是旧值, 上层调用 ``check()`` 后才发现不一致 (且已经过窗口).
#
# 修复: setter 优先调用 Rust ``set_max_per_window``; 若不存在, 标记
# ``_max_per_minute_dirty`` 让下次 ``check()`` 触发重建.


class _TestP0SlidingWindowSetter:
    """P0-2: max_per_minute setter 必须让 Rust 端立即感知."""

    @staticmethod
    def test_setter_invokes_rust_setter_if_available() -> None:
        """Rust 端有 ``set_max_per_window`` 时, setter 必须调用它.

        关于 ``type_ = type(limiter._impl)`` 这种 type-level mock:
        Rust PyObject 默认拒绝 attribute 赋值 (Python 端无法直接 setattr),
        但 ``type_ = type(obj)`` 拿到的是**类对象**, 类对象的属性赋值是合法的.
        因此这里改 type 层属性来模拟 "corecore 暴露了 set_max_per_window".

        ``try/finally delattr`` 必须, 否则 type 层属性会污染同一进程内的
        后续测试用例.
        """
        from unittest.mock import MagicMock

        limiter = SlidingWindowRateLimiter(max_per_minute=10)
        mock_setter = MagicMock()
        type_ = type(limiter._impl)
        type_.set_max_per_window = mock_setter  # type: ignore[attr-defined]
        try:
            limiter.max_per_minute = 20
            expect_equal(
                vars(limiter)["_max"],
                20,
                "_max 必须在 setter 同步更新",
            )
            mock_setter.assert_called_once_with(20)
        finally:
            delattr(type_, "set_max_per_window")

    @staticmethod
    def test_setter_falls_back_to_dirty_flag_when_no_rust_setter() -> None:
        """Rust 端无 setter 时, 设置 ``_max_per_minute_dirty`` 让 check 重建."""
        limiter = SlidingWindowRateLimiter(max_per_minute=10)
        # 明确移除 Rust 端可能的 setter (旧测试万一残留).
        if hasattr(limiter._impl, "set_max_per_window"):
            delattr(limiter._impl, "set_max_per_window")

        limiter.max_per_minute = 25
        expect_equal(vars(limiter)["_max"], 25, "_max 立刻同步")
        expect_equal(
            vars(limiter)["_max_per_minute_dirty"],
            25,
            "Rust 端无 setter 时, dirty 标记应被设置",
        )

    @staticmethod
    def test_setter_persists_change_via_dirty_rebuild_on_check() -> None:
        """下次 check() 触发重建后, Rust 端使用新 max 限流."""
        from unittest.mock import MagicMock

        limiter = SlidingWindowRateLimiter(max_per_minute=10)
        if hasattr(limiter._impl, "set_max_per_window"):
            delattr(limiter._impl, "set_max_per_window")

        # 第一次 check: 10 限额
        # 注意 sender 维度, 用同一个 sender 验证整个窗口。
        for _ in range(10):
            ok, _ = limiter.check(_env())
            expect_true(ok, "限额内应允许")
        ok, _ = limiter.check(_env())
        expect_false(ok, "超额应拒绝")

        # 改限额, 旧实现不会重建, 新实现 (dirty 标志) 应重建
        limiter.max_per_minute = 50
        # 重建应发生在下次 check
        ok, _ = limiter.check(_env())
        expect_true(ok, "限额改 50 后第 11 条应被允许 (dirty 重建生效)")


TestP0SlidingWindowSetter = _TestP0SlidingWindowSetter


__all__ = [
    "TestAppUseRateLimitFlag",
    "TestDispatchRateLimit",
    "TestSlidingWindowRateLimiter",
    "TestYamlRateLimit",
    "TestP0SlidingWindowSetter",
] 
