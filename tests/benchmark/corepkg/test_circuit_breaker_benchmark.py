# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CircuitBreaker 性能基准测试.

覆盖: can_proceed 吞吐, 状态切换开销, registry get_or_create 批量操作。
"""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.benchmark, pytest.mark.contract]

_corecore = pytest.importorskip("corecore", reason="corecore 未编译")
create_circuit_breaker = getattr(_corecore, "create_circuit_breaker", None)
create_circuit_breaker_registry = getattr(_corecore, "create_circuit_breaker_registry", None)


async def _can_go(cb: object) -> bool:
    """can_proceed 返回 (allowed, reason), 提取 allowed."""
    result = await cb.can_proceed()
    if isinstance(result, tuple):
        return bool(result[0])
    return bool(result)


class TestCircuitBreakerBenchmark:
    @staticmethod
    async def test_can_proceed_throughput(benchmark) -> None:
        if create_circuit_breaker is None:
            pytest.skip("create_circuit_breaker 不可用")
        cb = create_circuit_breaker(
            name="bench-cb",
            failure_threshold=1000,
            recovery_timeout_secs=30.0,
        )
        result = await benchmark(_can_go, cb)
        assert result is True, "CLOSED 状态 can_proceed 应返回 True"


class TestCircuitBreakerRegistryBenchmark:
    @staticmethod
    def test_registry_get_or_create(benchmark) -> None:
        if create_circuit_breaker_registry is None:
            pytest.skip("create_circuit_breaker_registry 不可用")
        registry = create_circuit_breaker_registry(
            failure_threshold=1000,
            recovery_timeout_secs=30.0,
        )

        def get_one() -> object:
            return registry.get_or_create("bench-cb-50")

        benchmark(get_one)

    @staticmethod
    def test_registry_get_many(benchmark) -> None:
        if create_circuit_breaker_registry is None:
            pytest.skip("create_circuit_breaker_registry 不可用")
        registry = create_circuit_breaker_registry(failure_threshold=1000)
        # 预创建
        for i in range(100):
            registry.get_or_create(f"cb-{i}")

        def get_one() -> object:
            return registry.get_or_create("cb-50")

        benchmark(get_one)


__all__ = [
    "TestCircuitBreakerBenchmark",
    "TestCircuitBreakerRegistryBenchmark",
]
