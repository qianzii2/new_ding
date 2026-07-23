# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""_CircuitBreakerRegistry 并发 / 隔离 / reset / stats 测试."""

from __future__ import annotations

import asyncio

import pytest

from corepkg.runtime.resilience import (
    CircuitBreakerConfig,
    CircuitState,
)
from corepkg.runtime.sender import _CircuitBreakerRegistry
from tests.unit.corepkg.asserts import expect_equal, expect_true

pytestmark = pytest.mark.concurrency


def _config() -> CircuitBreakerConfig:
    return CircuitBreakerConfig(
        failure_threshold=2,
        recovery_timeout=0.05,
        success_threshold=1,
    )


async def _force_open(breaker: object, times: int = 2) -> None:
    for _ in range(times):
        if await breaker.can_proceed():  # type: ignore[attr-defined]
            await breaker.record_failure()  # type: ignore[attr-defined]


class TestRegistryConcurrent:
    @staticmethod
    async def test_concurrent_get_or_create_returns_same_breaker() -> None:
        """多协程并发 get_or_create 同名,应只创建 1 次。"""
        reg = _CircuitBreakerRegistry(_config())
        names = ["bot-a"] * 32

        async def grab() -> object:
            return await reg.get_or_create("bot-a")

        breakers = await asyncio.gather(*(grab() for _ in names))
        unique_ids = {id(b) for b in breakers}
        expect_equal(len(unique_ids), 1, "并发同名应得到同一熔断器实例")

    @staticmethod
    async def test_different_peers_isolated() -> None:
        reg = _CircuitBreakerRegistry(_config())
        a = await reg.get_or_create("a")
        b = await reg.get_or_create("b")
        expect_true(a is not b, "不同 name 应得到不同熔断器")
        await _force_open(a)
        # b 不应被 a 的失败触发
        cb_b_state = b.state  # type: ignore[attr-defined]
        expect_true(
            cb_b_state != CircuitState.OPEN,
            "a 的失败不应导致 b 熔断",
        )


class TestRegistryReset:
    @staticmethod
    async def test_reset_single_breaker() -> None:
        reg = _CircuitBreakerRegistry(_config())
        a = await reg.get_or_create("a")
        await _force_open(a)
        reg.reset("a")
        # reset 后应回到 CLOSED
        expect_true(
            a.state == CircuitState.CLOSED,  # type: ignore[attr-defined]
            "reset 后熔断器应回到 CLOSED",
        )

    @staticmethod
    async def test_reset_all_breakers() -> None:
        reg = _CircuitBreakerRegistry(_config())
        a = await reg.get_or_create("a")
        b = await reg.get_or_create("b")
        await _force_open(a)
        await _force_open(b)
        reg.reset()
        expect_true(
            a.state == CircuitState.CLOSED,  # type: ignore[attr-defined]
            "reset() 应重置 a",
        )
        expect_true(
            b.state == CircuitState.CLOSED,  # type: ignore[attr-defined]
            "reset() 应重置 b",
        )

    @staticmethod
    async def test_reset_unknown_name_is_noop() -> None:
        reg = _CircuitBreakerRegistry(_config())
        # 不存在的 name 不应抛异常
        reg.reset("never-created")


class TestRegistryStats:
    @staticmethod
    async def test_get_stats_after_failure() -> None:
        reg = _CircuitBreakerRegistry(_config())
        a = await reg.get_or_create("a")
        await _force_open(a)
        stats = reg.get_stats()
        expect_true("a" in stats, "stats 应包含 a")
        a_stats = stats["a"]
        expect_true(
            a_stats.get("failure_count", 0) >= 1,
            "failure_count 应至少为 1",
        )

    @staticmethod
    async def test_get_stats_empty_initially() -> None:
        reg = _CircuitBreakerRegistry(_config())
        stats = reg.get_stats()
        expect_equal(stats, {}, "初始 stats 应为空字典")


class TestCircuitOpenError:
    @staticmethod
    async def test_open_circuit_rejects_can_proceed() -> None:
        reg = _CircuitBreakerRegistry(_config())
        a = await reg.get_or_create("a")
        await _force_open(a)
        # OPEN 状态下 can_proceed 返回 False
        can_go = await a.can_proceed()  # type: ignore[attr-defined]
        expect_true(not can_go, "OPEN 后 can_proceed 应返回 False")
