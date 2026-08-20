# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: CircuitBreaker — 每个 #[pymethod] 至少一条 Python 侧测试。

参照 pydantic-core 模式: Python 直接 import 真实 corecore，不 mock。
"""
from __future__ import annotations

import pytest

from corepkg.runtime.resilience import (
    CircuitBreaker,
    CircuitBreakerConfig,
    CircuitBreakerRegistry,
)


class TestCircuitBreakerFFI:
    """CircuitBreaker FFI 构造校验与返回值契约."""

    def test_construct_valid(self):
        cb = CircuitBreaker(name="test", failure_threshold=3, success_threshold=2, recovery_timeout_secs=30.0)
        assert cb.name == "test"

    def test_construct_empty_name_rejected(self):
        with pytest.raises(ValueError, match="name 不能为空"):
            CircuitBreaker(name="")

    def test_construct_name_too_long_rejected(self):
        with pytest.raises(ValueError, match="name 过长"):
            CircuitBreaker(name="a" * 257)

    def test_construct_zero_failure_threshold_rejected(self):
        with pytest.raises(ValueError, match="failure_threshold 必须 > 0"):
            CircuitBreaker(name="test", failure_threshold=0)

    def test_construct_zero_success_threshold_rejected(self):
        with pytest.raises(ValueError, match="success_threshold 必须 > 0"):
            CircuitBreaker(name="test", success_threshold=0)

    def test_construct_negative_recovery_rejected(self):
        with pytest.raises(ValueError, match="recovery_timeout_secs 必须是有限非负数"):
            CircuitBreaker(name="test", recovery_timeout_secs=-1.0)

    def test_construct_zero_half_open_limit_rejected(self):
        with pytest.raises(ValueError, match="half_open_limit 必须 > 0"):
            CircuitBreaker(name="test", half_open_limit=0)

    @pytest.mark.asyncio
    async def test_can_proceed_returns_tuple(self):
        cb = CircuitBreaker(name="test", failure_threshold=3, success_threshold=2, recovery_timeout_secs=30.0)
        result = await cb.can_proceed()
        assert isinstance(result, bool)
        assert result is True

    @pytest.mark.asyncio
    async def test_get_state_returns_snapshot(self):
        cb = CircuitBreaker(name="test", failure_threshold=3, success_threshold=2, recovery_timeout_secs=30.0)
        state = await cb.get_state()
        assert state.state == "CLOSED"
        assert state.failure_count == 0
        assert state.success_count == 0
        assert state.last_failure_elapsed is None

    @pytest.mark.asyncio
    async def test_opens_after_failures(self):
        cb = CircuitBreaker(name="test", failure_threshold=2, success_threshold=2, recovery_timeout_secs=30.0)
        await cb.record_failure()
        await cb.record_failure()
        state = await cb.get_state()
        assert state.state == "OPEN"

    @pytest.mark.asyncio
    async def test_half_open_limit(self):
        cb = CircuitBreaker(name="test", failure_threshold=1, success_threshold=2, recovery_timeout_secs=0.0, half_open_limit=1)
        await cb.record_failure()
        assert await cb.can_proceed()
        assert not await cb.can_proceed()

    @pytest.mark.asyncio
    async def test_reset(self):
        cb = CircuitBreaker(name="test", failure_threshold=1, success_threshold=2, recovery_timeout_secs=30.0)
        await cb.record_failure()
        state = await cb.get_state()
        assert state.state == "OPEN"
        await cb.reset()
        state = await cb.get_state()
        assert state.state == "CLOSED"


class TestCircuitBreakerRegistryFFI:
    """CircuitBreakerRegistry FFI 测试."""

    def test_get_or_create_same_name(self):
        reg = CircuitBreakerRegistry(failure_threshold=3)
        a = reg.get_or_create("svc")
        b = reg.get_or_create("svc")
        assert a is b

    def test_get_or_create_different_names(self):
        reg = CircuitBreakerRegistry()
        a = reg.get_or_create("a")
        b = reg.get_or_create("b")
        assert a is not b

    def test_names(self):
        reg = CircuitBreakerRegistry()
        reg.get_or_create("x")
        reg.get_or_create("y")
        assert set(reg.names()) == {"x", "y"}

    def test_contains(self):
        reg = CircuitBreakerRegistry()
        reg.get_or_create("x")
        assert "x" in reg
        assert "y" not in reg

    def test_len(self):
        reg = CircuitBreakerRegistry()
        assert len(reg) == 0
        reg.get_or_create("a")
        assert len(reg) == 1

    @pytest.mark.asyncio
    async def test_reset_clears_all(self):
        reg = CircuitBreakerRegistry(failure_threshold=1)
        cb = reg.get_or_create("a")
        await cb.record_failure()
        state = await cb.get_state()
        assert state.state == "OPEN"
        await reg.reset()
        new_cb = reg.get_or_create("a")
        state = await new_cb.get_state()
        assert state.state == "CLOSED"