# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""subscribe / unsubscribe 对称性 + dedup 契约回归测试.

观察到的潜在 bug:

1. ``EventBus.subscribe`` 不去重 — 同一 handler 重复注册后, publish 时会被
   调用多次. ``Subscription.unsubscribe`` 调 ``list.remove`` 移除**第一个**
   匹配项, 所以**多次** unsubscribe 才能彻底清除. 行为不对称, 极易踩坑.

2. ``TopicRegistry.subscribe`` 同样不 dedup — 同一 topic 下同一 handler
   多次注册, 后续分发会触发多次回调.

3. ``CommandBus.subscribe`` **不报错地覆盖**前一个 handler — 第二次
   subscribe 同 cmd_type 会静默替换, 调用方无感知.

Tests:
- :class:`TestEventBusSubscribeDedup` — EventBus 不重复触发同一 handler
- :class:`TestEventBusUnsubscribeIdempotent` — unsubscribe 幂等
- :class:`TestTopicRegistrySubscribeDedup` — TopicRegistry 不重复触发
- :class:`TestCommandBusSubscribeIsExplicit` — CommandBus 二次 subscribe 应报错

如果当前实现行为不匹配 (重复触发), 测试会失败. 这是**发现 bug** 的信号.
修代码时把失败测试改 ``xfail`` 标记; 修完拿掉. 重点是**让 bug 暴露**.
"""

from __future__ import annotations

import pytest

from corepkg.contracts.commands import Command, CommandBus
from corepkg.contracts.intent import Intent
from corepkg.contracts.semantic import SemanticTopic, TopicRegistry
from corepkg.runtime.event import EventBus
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_raises,
)


# ---------------------------------------------------------------------------
# 测试用事件类型
# ---------------------------------------------------------------------------


class _TickEvent:
    """空标记类作为事件类型键 (msgspec.Struct 也行, dataclass 也行,
    只要 identity-based key 即可)."""

    def __repr__(self) -> str:
        return "_TickEvent()"


class _SampleIntent(Intent, frozen=True, kw_only=True):
    """最小 Intent 子类, 给 CommandBus 测试用."""

    kind: str = "sample"  # type: ignore[assignment]


class _SampleCommand(Command, frozen=True, kw_only=True):
    """最小 Command 子类, 给 CommandBus 测试用."""

    kind: str = "sample_cmd"  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# EventBus
# ---------------------------------------------------------------------------


class TestEventBusSubscribeDedup:
    """``EventBus.subscribe`` 重复注册同一 handler 应当 dedup, 只触发一次."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_repeat_subscribe_triggers_once() -> None:
        """同 handler 重复 subscribe 3 次, publish 一次应只触发 1 次回调."""
        bus = EventBus()
        evt_type = _TickEvent

        call_count: list[int] = [0]

        async def handler(_e: object) -> None:
            call_count[0] += 1

        # 重复注册 3 次
        for _ in range(3):
            bus.subscribe(evt_type, handler)

        await bus.publish(_TickEvent())  # type: ignore[arg-type]

        expect_equal(
            call_count[0],
            1,
            f"dedup 后应只触发 1 次, 实际 {call_count[0]} 次",
        )

    @staticmethod
    @pytest.mark.asyncio
    async def test_repeat_subscribe_then_unsubscribe_removes_all() -> None:
        """重复 subscribe 后, 一次 unsubscribe 应清掉所有相同 handler."""
        bus = EventBus()
        evt_type = _TickEvent

        call_count: list[int] = [0]

        async def handler(_e: object) -> None:
            call_count[0] += 1

        subs = [bus.subscribe(evt_type, handler) for _ in range(3)]
        # 仅 unsubscribe 一次
        subs[0].unsubscribe()
        await bus.publish(_TickEvent())  # type: ignore[arg-type]

        expect_equal(
            call_count[0],
            0,
            f"unsubscribe 一次后应 0 次触发, 实际 {call_count[0]} 次",
        )


class TestEventBusUnsubscribeIdempotent:
    """``Subscription.unsubscribe`` 应幂等."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_double_unsubscribe_no_error() -> None:
        bus = EventBus()
        evt_type = _TickEvent

        async def handler(_e: object) -> None:
            pass

        sub = bus.subscribe(evt_type, handler)
        sub.unsubscribe()
        # 第二次 unsubscribe 不应抛 ValueError
        sub.unsubscribe()

    @staticmethod
    @pytest.mark.asyncio
    async def test_unsubscribe_unknown_event_type_no_error() -> None:
        """从未被 subscribe 过的 event_type 上 unsubscribe 不应报错."""
        bus = EventBus()

        async def handler(_e: object) -> None:
            pass

        sub = bus.subscribe(_TickEvent, handler)
        # 模拟 event_type 已被清空的极端情况
        sub._event_type = int  # type: ignore[attr-defined]
        sub.unsubscribe()  # 不应抛 KeyError


# ---------------------------------------------------------------------------
# TopicRegistry
# ---------------------------------------------------------------------------


class TestTopicRegistrySubscribeDedup:
    """``TopicRegistry.subscribe`` 重复注册同 handler 应只触发一次."""

    @staticmethod
    def test_repeat_subscribe_keeps_single_subscriber() -> None:
        TopicRegistry.reset()
        reg = TopicRegistry.instance()
        topic = SemanticTopic(kind="intent", version=1, action="order.query")

        call_count: list[int] = [0]

        def handler(_e: object) -> None:
            call_count[0] += 1

        for _ in range(3):
            reg.subscribe(topic, handler)

        subs = reg.subscribers(topic)
        # dedup 后应只有 1 个, 当前实现会保留 3 个 -> 暴露 bug
        expect_equal(
            len(subs),
            1,
            f"dedup 后 subscribers 应 = 1, 实际 = {len(subs)} (bug 暴露: 多次注册未去重)",
        )


# ---------------------------------------------------------------------------
# CommandBus
# ---------------------------------------------------------------------------


class TestCommandBusSubscribeIsExplicit:
    """``CommandBus.subscribe`` 重复注册应显式失败 (而非静默覆盖)."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_repeat_subscribe_raises() -> None:
        bus = CommandBus()

        async def handler1(_cmd: _SampleCommand) -> list[Intent]:
            return []

        async def handler2(_cmd: _SampleCommand) -> list[Intent]:
            return []

        bus.subscribe(_SampleCommand, handler1)
        # 二次 subscribe 同 cmd_type, 当前实现: 静默覆盖 handler1.
        # 期望: 抛 ValueError (或类似) 提示调用方.
        expect_raises(ValueError, bus.subscribe, _SampleCommand, handler2)

    @staticmethod
    @pytest.mark.asyncio
    async def test_repeat_subscribe_raises_on_different_handler() -> None:
        """同一 cmd_type 重复订阅不同 handler 应抛 ValueError, 防止意外覆盖."""
        bus = CommandBus()

        async def handler1(_cmd: _SampleCommand) -> list[Intent]:
            return []

        async def handler2(_cmd: _SampleCommand) -> list[Intent]:
            return []

        bus.subscribe(_SampleCommand, handler1)
        # 二次 subscribe 同 cmd_type 不同 handler, 应抛 ValueError
        expect_raises(ValueError, bus.subscribe, _SampleCommand, handler2)


__all__ = [
    "TestCommandBusSubscribeIsExplicit",
    "TestEventBusSubscribeDedup",
    "TestEventBusUnsubscribeIdempotent",
    "TestTopicRegistrySubscribeDedup",
]
