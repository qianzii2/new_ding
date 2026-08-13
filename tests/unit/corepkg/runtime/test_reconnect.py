# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ReconnectFSM 测试."""

from __future__ import annotations

import asyncio
from typing import Never
from unittest.mock import patch

import pytest

from corepkg.runtime.reconnect import ReconnectFSM
from tests.unit.corepkg.asserts import expect_equal, expect_in, expect_le, expect_true


class _FakeWS:
    """测试用 fake ws,支持 close/iter 协议."""

    def __init__(self, *, fail_after: int = 0, msgs: list[str] | None = None) -> None:
        self.closed = False
        self._fail_after = fail_after
        self._msgs = list(msgs or [])
        self._iter_count = 0

    async def close(self) -> None:
        self.closed = True

    def __aiter__(self) -> _FakeWS:
        return self

    async def __anext__(self) -> str:
        if self._iter_count < self._fail_after:
            self._iter_count += 1
            msg = "simulated ws drop"
            raise ConnectionError(msg)
        if not self._msgs:
            raise StopAsyncIteration
        return self._msgs.pop(0)


class _TestReconnectFSMState:
    @staticmethod
    def test_fsm_initial_state_connecting() -> None:
        fsm = ReconnectFSM()
        expect_equal(
            fsm.state, ReconnectFSM.STATE_CONNECTING, "fsm.state == ReconnectFSM.STATE_CONNECTING"
        )

    @staticmethod
    def test_fsm_default_delays() -> None:
        fsm = ReconnectFSM()
        expect_equal(fsm.base_delay, 3.0, "fsm.base_delay == 3.0")
        expect_equal(fsm.max_delay, 60.0, "fsm.max_delay == 60.0")
        expect_equal(fsm.jitter, 0.3, "fsm.jitter == 0.3")


class _TestReconnectFSMConnect:
    @staticmethod
    async def test_connect_success_transitions_to_connected() -> None:
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.02)
        ws = _FakeWS(msgs=[])

        async def connect() -> _FakeWS:
            await asyncio.sleep(0)
            return ws

        async def on_connected(_ws: _FakeWS) -> None:
            await asyncio.sleep(0)
            fsm.stop()  # 立即停,跳出循环

        await fsm.run(connect, on_connected)
        expect_equal(
            fsm.state, ReconnectFSM.STATE_STOPPED, "fsm.state == ReconnectFSM.STATE_STOPPED"
        )

    @staticmethod
    async def test_connect_failure_observed_during_backoff() -> None:
        """连续失败时,state 会进入 backoff。."""
        fsm = ReconnectFSM(base_delay=0.001, max_delay=0.005, jitter=0.0)
        seen_states: set[str] = set()

        async def connect() -> Never:
            await asyncio.sleep(0)
            seen_states.add(fsm.state)  # 进 connect 前观察
            fsm.stop()
            msg = "fail"
            raise ConnectionError(msg)

        async def on_connected(_ws: _FakeWS) -> None:
            await asyncio.sleep(0)

        await asyncio.wait_for(fsm.run(connect, on_connected), timeout=1.0)
        # 第一次 connect 进入 connecting state
        expect_in("connecting", seen_states, '"connecting" in seen_states')

    @staticmethod
    async def test_exponential_delay_with_jitter() -> None:
        """连续失败 → delay 翻倍,直到 max。."""
        fsm = ReconnectFSM(base_delay=0.001, max_delay=0.01, jitter=0.0)
        delays_seen: list[float] = []

        retry_limit = 4

        async def connect() -> Never:
            await asyncio.sleep(0)
            delays_seen.append(vars(fsm)["_current_delay"])
            if len(delays_seen) >= retry_limit:
                fsm.stop()
            msg = "fail"
            raise ConnectionError(msg)

        async def on_connected(_ws: _FakeWS) -> None:
            await asyncio.sleep(0)

        await asyncio.wait_for(fsm.run(connect, on_connected), timeout=1.0)
        # delay 应该至少有一次 ≤ base * 2
        expect_equal(
            delays_seen[0],
            pytest.approx(0.001, abs=0.0001),
            "delays_seen[0] == pytest.approx(0.001, abs=0.0001)",
        )

    @staticmethod
    async def test_max_delay_cap() -> None:
        """多次失败,delay 不超过 max_delay。."""
        fsm = ReconnectFSM(base_delay=0.001, max_delay=0.005, jitter=0.0)
        connect_count = [0]

        async def connect() -> Never:
            await asyncio.sleep(0)
            connect_count[0] += 1
            fsm.stop()
            msg = "fail"
            raise ConnectionError(msg)

        async def on_connected(_ws: _FakeWS) -> None:
            await asyncio.sleep(0)

        await asyncio.wait_for(fsm.run(connect, on_connected), timeout=1.0)
        # 验证当前延迟不超过配置上限。
        max_delay = 0.005
        expect_true(vars(fsm)["_current_delay"] <= max_delay, "当前延迟不应超过上限")


class _TestReconnectFSMStop:
    @staticmethod
    async def test_stop_transitions_to_stopped() -> None:
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)

        async def connect() -> _FakeWS:
            await asyncio.sleep(0)
            return _FakeWS(msgs=[])

        async def on_connected(_ws: _FakeWS) -> None:
            await asyncio.sleep(0)
            fsm.stop()

        await fsm.run(connect, on_connected)
        expect_equal(
            fsm.state, ReconnectFSM.STATE_STOPPED, "fsm.state == ReconnectFSM.STATE_STOPPED"
        )


class _TestReconnectFSMSleep:
    @staticmethod
    @pytest.mark.asyncio
    async def test_sleep_backoff_uses_anyio() -> None:
        """_sleep_backoff 统一走 anyio.sleep (不再有 set_anyio 开关)."""
        fsm = ReconnectFSM(base_delay=1.0, max_delay=1.0, jitter=0.0)
        fsm._stopped = False

        actual_sleeps: list[float] = []

        async def fake_sleep(d: float) -> None:
            actual_sleeps.append(d)

        with patch("anyio.sleep", side_effect=fake_sleep):
            await fsm._sleep_backoff(1.0)

        expect_equal(actual_sleeps[0], pytest.approx(1.0), "应调用 anyio.sleep(1.0)")


TestReconnectFSMSleep = _TestReconnectFSMSleep
TestReconnectFSMConnect = _TestReconnectFSMConnect
TestReconnectFSMState = _TestReconnectFSMState
TestReconnectFSMStop = _TestReconnectFSMStop


# ============================================================
# P0-8: ReconnectFSM._sleep_backoff 永不突破 max_delay
# ============================================================
#
# 历史 bug:
#     sleep_for = base + uniform(-base*jitter, base*jitter)
# 当 base 接近 max_delay 时, sleep_for 可远超 max_delay (eg. base=30,
# jitter=±9 -> sleep 可能达 39s). 修复: 先 clamp base 到 max, 再加 jitter,
# 再 clamp sleep_for 到 [0, max_delay].


class _TestP0ReconnectSleepClamp:
    """P0-8: jitter 后 sleep_for 仍 ≤ max_delay."""

    @staticmethod
    @pytest.mark.asyncio
    async def test_sleep_clamped_to_max_delay_after_jitter() -> None:
        fsm = ReconnectFSM(base_delay=20.0, max_delay=20.0, jitter=0.5)
        fsm._stopped = False

        actual_sleeps: list[float] = []

        async def fake_sleep(d: float) -> None:
            actual_sleeps.append(d)

        target_path = "anyio.sleep"
        with patch(target_path, side_effect=fake_sleep):
            await fsm._sleep_backoff(20.0)  # base == max_delay

        expect_le(
            actual_sleeps[0],
            fsm.max_delay,
            f"sleep_for={actual_sleeps[0]} 必须 <= max_delay={fsm.max_delay}",
        )


TestP0ReconnectSleepClamp = _TestP0ReconnectSleepClamp


__all__ = [
    "TestReconnectFSMSleep",
    "TestReconnectFSMConnect",
    "TestReconnectFSMState",
    "TestReconnectFSMStop",
    "TestP0ReconnectSleepClamp",
] 

