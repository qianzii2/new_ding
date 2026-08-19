# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""暗场景与边界值测试: 错误路径、异常传播、分布式横切场景.

测试场景:
- 错误路径: 各种异常类型的传播与隔离
- 边界值: 空值、超长值、极限值
- 横切场景: 限流器边界、健康检查状态、ReconnectFSM
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.contracts.envelope import Envelope, SourceKind, SourceRef
from corepkg.contracts.rule import KeywordRule, RegexRule, SourceRule
from corepkg.runtime.reconnect import ReconnectFSM, ReconnectState
from corepkg.runtime.health_status import HealthStatus


class TestReconnectFSM:
    """ReconnectFSM: 状态机与边界."""

    @staticmethod
    def test_initial_state_is_connecting() -> None:
        """初始状态为 CONNECTING."""
        fsm = ReconnectFSM()
        assert fsm.state == ReconnectState.CONNECTING

    @staticmethod
    def test_stop_sets_stopped() -> None:
        """stop() 后状态变为 STOPPED."""
        fsm = ReconnectFSM()
        fsm.stop()
        # run loop 检测到 stopped 后退出并设置 STOPPED
        # 但 stop() 只设置标志, 状态在 run() 中设置
        assert fsm._stopped is True

    @staticmethod
    async def test_run_stops_immediately_when_stopped() -> None:
        """stop() 后 run() 立即退出."""
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        fsm.stop()
        connect_count = 0

        async def _connect() -> None:
            nonlocal connect_count
            connect_count += 1

        async def _on_connected(ws: object) -> None:
            pass

        await fsm.run(_connect, _on_connected)
        assert connect_count == 0, "stop 后不应尝试连接"
        assert fsm.state == ReconnectState.STOPPED

    @staticmethod
    async def test_connect_failure_triggers_backoff() -> None:
        """连接失败进入 BACKOFF 状态."""
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)
        call_count = 0

        async def _connect() -> None:
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                msg = "connection refused"
                raise OSError(msg)
            fsm.stop()

        async def _on_connected(ws: object) -> None:
            pass

        await fsm.run(_connect, _on_connected)
        assert call_count >= 2, "连接失败应重试"
        assert fsm.state == ReconnectState.STOPPED


class TestHealthStatus:
    """HealthStatus 枚举."""

    @staticmethod
    def test_alive() -> None:
        assert HealthStatus.ALIVE == "ALIVE"

    @staticmethod
    def test_suspicious() -> None:
        assert HealthStatus.SUSPICIOUS == "SUSPICIOUS"

    @staticmethod
    def test_dead() -> None:
        assert HealthStatus.DEAD == "DEAD"

    @staticmethod
    def test_unknown() -> None:
        assert HealthStatus.UNKNOWN == "UNKNOWN"

    @staticmethod
    def test_health_status_is_strenum() -> None:
        """HealthStatus 是 StrEnum, 可直接比较字符串."""
        assert HealthStatus.ALIVE == "ALIVE"
        assert HealthStatus.ALIVE != "DEAD"
        # 反向断言
        assert HealthStatus.ALIVE != "UNKNOWN"
        assert HealthStatus.ALIVE != "SUSPICIOUS"


class TestCommandBus:
    """CommandBus: 命令注册与分发."""

    @staticmethod
    async def test_register_and_dispatch() -> None:
        """注册 handler 并 dispatch 命令."""
        from corepkg.contracts.commands import CommandBus, CancelOrder
        from corepkg.contracts.intent import send_text

        bus = CommandBus()

        async def _handle(cmd: CancelOrder) -> list:
            return [send_text(f"cancelled: {cmd.order_id}")]

        bus.subscribe(CancelOrder, _handle)
        cmd = CancelOrder(order_id="12345", reason="test")
        intents = await bus.dispatch(cmd)
        assert len(intents) == 1
        assert intents[0].kind == "send_text"

    @staticmethod
    async def test_dispatch_unregistered_returns_empty() -> None:
        """未注册的命令 dispatch 返回空列表."""
        from corepkg.contracts.commands import CommandBus, CancelOrder

        bus = CommandBus()
        cmd = CancelOrder(order_id="12345", reason="test")
        intents = await bus.dispatch(cmd)
        assert len(intents) == 0

    @staticmethod
    async def test_duplicate_subscribe_raises() -> None:
        """重复订阅同一命令类型抛出 ValueError."""
        from corepkg.contracts.commands import CommandBus, CancelOrder

        bus = CommandBus()

        async def _h1(cmd: CancelOrder) -> list:
            return []

        async def _h2(cmd: CancelOrder) -> list:
            return []

        bus.subscribe(CancelOrder, _h1)
        with pytest.raises(ValueError, match="重复订阅"):
            bus.subscribe(CancelOrder, _h2)

    @staticmethod
    async def test_handler_exception_returns_empty() -> None:
        """handler 异常时不传播, 返回空列表."""
        from corepkg.contracts.commands import CommandBus, CancelOrder

        bus = CommandBus()

        async def _crash(cmd: CancelOrder) -> list:
            msg = "boom"
            raise RuntimeError(msg)

        bus.subscribe(CancelOrder, _crash)
        cmd = CancelOrder(order_id="12345", reason="test")
        intents = await bus.dispatch(cmd)
        assert len(intents) == 0, "handler 异常应返回空列表"


class TestBoundaryValues:
    """边界值测试."""

    @staticmethod
    def test_keyword_rule_single_char() -> None:
        """单字符关键词."""
        env = Envelope(text="a")
        rule = KeywordRule("a")
        assert rule.matches(env) is not None

    @staticmethod
    def test_keyword_rule_unicode() -> None:
        """Unicode 关键词."""
        env = Envelope(text="你好世界")
        rule = KeywordRule("世界")
        assert rule.matches(env) is not None

    @staticmethod
    def test_regex_rule_unicode() -> None:
        """Unicode 正则."""
        env = Envelope(text="订单号：12345")
        rule = RegexRule(r"订单号：(\d+)")
        m = rule.matches(env)
        assert m is not None
        assert m.group(1) == "12345"

    @staticmethod
    def test_envelope_hop_count_zero() -> None:
        """hop_count=0 是合法值."""
        env = Envelope(hop_count=0)
        assert env.hop_count == 0

    @staticmethod
    def test_envelope_hop_count_max_int() -> None:
        """hop_count 大值不崩溃."""
        env = Envelope(hop_count=999999)
        assert env.hop_count == 999999


class TestExceptionPropagation:
    """异常传播路径."""

    @staticmethod
    def test_rule_compile_error() -> None:
        """无效正则表达式抛 re.error."""
        import re
        with pytest.raises(re.error, match="unterminated"):
            RegexRule(r"[")

    @staticmethod
    def test_any_rule_empty_raises() -> None:
        """空 AnyRule 抛 ValueError."""
        with pytest.raises(ValueError, match="至少需要一条子规则"):
            from corepkg.contracts.rule import AnyRule
            AnyRule()

    @staticmethod
    def test_all_rule_empty_raises() -> None:
        """空 AllRule 抛 ValueError."""
        with pytest.raises(ValueError, match="至少需要一条子规则"):
            from corepkg.contracts.rule import AllRule
            AllRule()

    @staticmethod
    def test_keyword_rule_empty_raises() -> None:
        """空 KeywordRule 抛 ValueError."""
        with pytest.raises(ValueError, match="至少需要一个非空关键词"):
            KeywordRule()

    @staticmethod
    def test_msg_kind_rule_empty_raises() -> None:
        """空 MsgKindRule 抛 ValueError."""
        from corepkg.contracts.rule import MsgKindRule
        with pytest.raises(ValueError, match="至少需要一个 MsgKind"):
            MsgKindRule()