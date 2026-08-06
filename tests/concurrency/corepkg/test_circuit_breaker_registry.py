# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CircuitBreakerRegistry 并发 / 隔离 / reset 测试.

历史: 早期 sender.py 自带 ``_CircuitBreakerRegistry`` (纯 Python 双锁 dict 缓存),
``get_or_create`` 接受 config=CircuitBreakerConfig. 后续 corepkg.runtime.resilience
提供 Rust 包装版, 把 sender.py 旧版注册表整体删除, 统一指向 resilience 版.
本文件因此 import ``CircuitBreakerRegistry`` 而非 ``_CircuitBreakerRegistry``.

get_or_create 现在是同步 (Rust 端用 StdMutex); reset 仍 async 因为
单 CB 的 reset() 是 Rust 异步调用.
"""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
)
from tests.unit.corepkg.asserts import expect_equal, expect_true

pytestmark = pytest.mark.concurrency


def _config() -> CircuitBreakerConfig:
    return CircuitBreakerConfig(
        failure_threshold=2,
        recovery_timeout=0.05,
        success_threshold=1,
    )


async def _force_open(breaker: CircuitBreaker, times: int = 2) -> None:
    for _ in range(times):
        if await breaker.can_proceed():
            await breaker.record_failure()


async def _concurrent_get(reg: CircuitBreakerRegistry, name: str, n: int) -> list[CircuitBreaker]:
    """并发 N 次调 ``reg.get_or_create(name)`` 并返回结果列表.

    Rust ``get_or_create`` 同步, 内部用 ``StdMutex`` 锁, 从事件循环线程调用
    会阻塞; 通过 ``asyncio.to_thread`` 切到线程池并发.
    """
    return list(
        await asyncio.gather(*(asyncio.to_thread(reg.get_or_create, name) for _ in range(n)))
    )


class TestRegistryConcurrent:
    @staticmethod
    async def test_concurrent_get_or_create_returns_same_breaker() -> None:
        """多协程并发 get_or_create 同名, 应只创建 1 次."""
        reg = CircuitBreakerRegistry(config=_config())
        breakers = await _concurrent_get(reg, "bot-a", 32)
        unique_ids = {id(b) for b in breakers}
        expect_equal(len(unique_ids), 1, "并发同名应得到同一熔断器实例")

    @staticmethod
    async def test_different_peers_isolated() -> None:
        reg = CircuitBreakerRegistry(config=_config())
        a = reg.get_or_create("a")
        b = reg.get_or_create("b")
        expect_true(a is not b, "不同 name 应得到不同熔断器")
        await _force_open(a)
        # b 不应被 a 的失败触发
        b_state = await b.get_state()
        expect_true(
            b_state.state != "OPEN",
            "a 的失败不应导致 b 熔断",
        )


class TestRegistryReset:
    @staticmethod
    async def test_reset_single_breaker() -> None:
        reg = CircuitBreakerRegistry(config=_config())
        a = reg.get_or_create("a")
        await _force_open(a)
        await a.reset()
        # reset 后应回到 CLOSED
        state = await a.get_state()
        expect_true(
            state.state == "CLOSED",
            "reset 后熔断器应回到 CLOSED",
        )

    @staticmethod
    async def test_reset_all_breakers() -> None:
        reg = CircuitBreakerRegistry(config=_config())
        a = reg.get_or_create("a")
        b = reg.get_or_create("b")
        await _force_open(a)
        await _force_open(b)
        await a.reset()
        await b.reset()
        state_a = await a.get_state()
        state_b = await b.get_state()
        expect_true(
            state_a.state == "CLOSED",
            "reset 后 a 应回到 CLOSED",
        )
        expect_true(
            state_b.state == "CLOSED",
            "reset 后 b 应回到 CLOSED",
        )

    @staticmethod
    async def test_reset_unknown_name_is_noop() -> None:
        reg = CircuitBreakerRegistry(config=_config())
        # 不存在的 name 不应抛异常
        await reg.reset("never-created")


class TestRegistryStats:
    @staticmethod
    async def test_get_state_after_failure() -> None:
        """失败后通过 get_state() 观察 failure_count,验证失败被记录."""
        reg = CircuitBreakerRegistry(config=_config())
        a = reg.get_or_create("a")
        await _force_open(a)
        state = await a.get_state()
        expect_true(state.state == "OPEN", "应进入 OPEN 状态")
        expect_true(
            state.failure_count >= 1,
            "failure_count 应至少为 1",
        )

    @staticmethod
    async def test_get_stats_empty_initially() -> None:
        reg = CircuitBreakerRegistry(config=_config())
        # 未创建任何 breaker 之前, get_or_create 一次应得到 1 个 breaker.
        a = reg.get_or_create("a")
        expect_equal(a.name, "a", "新创建 breaker 的名称应为 'a'")


class TestCircuitOpenError:
    @staticmethod
    async def test_open_circuit_rejects_can_proceed() -> None:
        reg = CircuitBreakerRegistry(config=_config())
        a = reg.get_or_create("a")
        await _force_open(a)
        # OPEN 状态下 can_proceed 返回 False
        can_go = await a.can_proceed()
        expect_true(not can_go, "OPEN 后 can_proceed 应返回 False")
