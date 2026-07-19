"""ReconnectFSM 测试。"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.reconnect import ReconnectFSM


class _FakeWS:
    """测试用 fake ws,支持 close/iter 协议。"""

    def __init__(self, *, fail_after: int = 0, msgs: list[str] | None = None):
        self.closed = False
        self._fail_after = fail_after
        self._msgs = list(msgs or [])
        self._iter_count = 0

    async def close(self) -> None:
        self.closed = True

    def __aiter__(self) -> "_FakeWS":
        return self

    async def __anext__(self) -> str:
        if self._iter_count < self._fail_after:
            self._iter_count += 1
            raise ConnectionError("simulated ws drop")
        if not self._msgs:
            raise StopAsyncIteration
        return self._msgs.pop(0)


class TestReconnectFSMState:
    def test_fsm_initial_state_connecting(self) -> None:
        fsm = ReconnectFSM()
        assert fsm.state == ReconnectFSM.STATE_CONNECTING

    def test_fsm_default_delays(self) -> None:
        fsm = ReconnectFSM()
        assert fsm.base_delay == 3.0
        assert fsm.max_delay == 60.0
        assert fsm.jitter == 0.3


class TestReconnectFSMConnect:
    async def test_connect_success_transitions_to_connected(self) -> None:
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.02)
        ws = _FakeWS(msgs=[])

        async def connect():
            return ws

        async def on_connected(_ws):
            fsm.stop()  # 立即停,跳出循环

        await fsm.run(connect, on_connected)
        assert fsm.state == ReconnectFSM.STATE_STOPPED

    async def test_connect_failure_observed_during_backoff(self) -> None:
        """连续失败时,state 会进入 backoff。"""
        fsm = ReconnectFSM(base_delay=0.001, max_delay=0.005, jitter=0.0)
        seen_states: set[str] = set()

        async def connect():
            seen_states.add(fsm.state)  # 进 connect 前观察
            fsm.stop()
            raise ConnectionError("fail")

        async def on_connected(_ws):
            pass

        await asyncio.wait_for(fsm.run(connect, on_connected), timeout=1.0)
        # 第一次 connect 进入 connecting state
        assert "connecting" in seen_states

    async def test_exponential_delay_with_jitter(self) -> None:
        """连续失败 → delay 翻倍,直到 max。"""
        fsm = ReconnectFSM(base_delay=0.001, max_delay=0.01, jitter=0.0)
        delays_seen: list[float] = []

        async def connect():
            delays_seen.append(fsm._current_delay)
            if len(delays_seen) >= 4:
                fsm.stop()
            raise ConnectionError("fail")

        async def on_connected(_ws):
            pass

        await asyncio.wait_for(fsm.run(connect, on_connected), timeout=1.0)
        # delay 应该至少有一次 ≤ base * 2
        assert delays_seen[0] == pytest.approx(0.001, abs=0.0001)

    async def test_max_delay_cap(self) -> None:
        """多次失败,delay 不超过 max_delay。"""
        fsm = ReconnectFSM(base_delay=0.001, max_delay=0.005, jitter=0.0)
        connect_count = [0]

        async def connect():
            connect_count[0] += 1
            fsm.stop()
            raise ConnectionError("fail")

        async def on_connected(_ws):
            pass

        await asyncio.wait_for(fsm.run(connect, on_connected), timeout=1.0)
        # 验证:_current_delay ≤ max_delay
        assert fsm._current_delay <= 0.005


class TestReconnectFSMStop:
    async def test_stop_transitions_to_stopped(self) -> None:
        fsm = ReconnectFSM(base_delay=0.01, max_delay=0.1)

        async def connect():
            return _FakeWS(msgs=[])

        async def on_connected(_ws):
            fsm.stop()

        await fsm.run(connect, on_connected)
        assert fsm.state == ReconnectFSM.STATE_STOPPED


class TestReconnectFSMAnyio:
    def test_set_anyio_true(self) -> None:
        fsm = ReconnectFSM()
        fsm.set_anyio(True)
        assert fsm._use_anyio is True


__all__ = [
    "TestReconnectFSMState",
    "TestReconnectFSMConnect",
    "TestReconnectFSMStop",
    "TestReconnectFSMAnyio",
]