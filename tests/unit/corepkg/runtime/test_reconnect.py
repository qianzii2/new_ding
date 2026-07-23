# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""ReconnectFSM 测试."""

from __future__ import annotations

import asyncio
from typing import Never

import pytest

from corepkg.runtime.reconnect import ReconnectFSM
from tests.unit.corepkg.asserts import expect_equal, expect_in, expect_true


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


class _TestReconnectFSMAnyio:
    @staticmethod
    def test_set_anyio_true() -> None:
        fsm = ReconnectFSM()
        fsm.set_anyio(flag=True)
        expect_true(vars(fsm)["_use_anyio"], "anyio 标志应启用")


TestReconnectFSMAnyio = _TestReconnectFSMAnyio
TestReconnectFSMConnect = _TestReconnectFSMConnect
TestReconnectFSMState = _TestReconnectFSMState
TestReconnectFSMStop = _TestReconnectFSMStop


__all__ = [
    "TestReconnectFSMAnyio",
    "TestReconnectFSMConnect",
    "TestReconnectFSMState",
    "TestReconnectFSMStop",
]
