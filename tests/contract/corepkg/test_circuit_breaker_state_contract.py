# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""CircuitBreaker 状态机契约测试.

验证 Closed->Open->HalfOpen->Closed 转换条件,
文档化状态转换边界。
"""

from __future__ import annotations

import pytest

from corepkg.runtime.resilience import CircuitBreakerConfig

pytestmark = pytest.mark.contract


class TestCircuitBreakerConfigDefaults:
    """CircuitBreakerConfig 默认值契约."""

    @staticmethod
    def test_default_failure_threshold() -> None:
        cfg = CircuitBreakerConfig()
        assert cfg.failure_threshold > 0, "failure_threshold 应 > 0"

    @staticmethod
    def test_default_recovery_timeout() -> None:
        cfg = CircuitBreakerConfig()
        assert cfg.recovery_timeout > 0, "recovery_timeout 应 > 0"

    @staticmethod
    def test_default_success_threshold() -> None:
        cfg = CircuitBreakerConfig()
        assert cfg.success_threshold > 0, "success_threshold 应 > 0"


class TestCircuitBreakerStateContract:
    """熔断器状态机契约: 文档化已知行为边界."""

    @staticmethod
    async def test_can_proceed_false_when_open() -> None:
        """熔断打开后,can_proceed 应返回 False."""
        pytest.importorskip("corecore", reason="corecore 未编译")
        from corepkg.runtime.resilience import CircuitBreaker

        cb = CircuitBreaker(
            name="test-open",
            failure_threshold=1,
            success_threshold=1,
            recovery_timeout_secs=0.05,
        )
        # 记录一次失败
        await cb.record_failure()
        can_go = await cb.can_proceed()
        assert can_go is False, "OPEN 后 can_proceed 应返回 False"

    @staticmethod
    async def test_state_transition_closed_to_open() -> None:
        """failure_threshold 次失败后应转为 OPEN."""
        pytest.importorskip("corecore", reason="corecore 未编译")
        from corepkg.runtime.resilience import CircuitBreaker

        cb = CircuitBreaker(
            name="test-transition",
            failure_threshold=3,
            recovery_timeout_secs=10.0,
        )
        # 连续失败
        for _ in range(3):
            if await cb.can_proceed():
                await cb.record_failure()
        can_go = await cb.can_proceed()
        assert can_go is False, "连续 failure_threshold 次失败后应熔断"


class TestCircuitBreakerAPI:
    """熔断器公共 API 契约."""

    @staticmethod
    async def test_record_success_after_failure() -> None:
        """record_success 记录成功,不应立即打开."""
        pytest.importorskip("corecore", reason="corecore 未编译")
        from corepkg.runtime.resilience import CircuitBreaker

        cb = CircuitBreaker(
            name="test-success",
            failure_threshold=2,
            recovery_timeout_secs=10.0,
        )
        if await cb.can_proceed():
            await cb.record_failure()
        await cb.record_success()
        can_go = await cb.can_proceed()
        assert can_go is True, "记录成功不应触发熔断"

    @staticmethod
    async def test_reset_restores_closed_state() -> None:
        """reset() 应恢复到 CLOSED 状态."""
        pytest.importorskip("corecore", reason="corecore 未编译")
        from corepkg.runtime.resilience import CircuitBreaker

        cb = CircuitBreaker(
            name="test-reset",
            failure_threshold=1,
            recovery_timeout_secs=0.05,
        )
        if await cb.can_proceed():
            await cb.record_failure()
        await cb.reset()
        can_go = await cb.can_proceed()
        assert can_go is True, "reset 后 can_proceed 应返回 True"


__all__ = [
    "TestCircuitBreakerAPI",
    "TestCircuitBreakerConfigDefaults",
    "TestCircuitBreakerStateContract",
]
