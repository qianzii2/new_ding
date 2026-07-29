# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""RetryConfig 退避数学契约测试.

验证 calculate_delay 的 jitter 边界、max_delay 上限、退避因子正确性。
"""

from __future__ import annotations

import pytest

from corepkg.runtime.resilience import RetryConfig
from tests.contract.asserts import expect_ge, expect_true

pytestmark = pytest.mark.contract


class TestRetryConfigDefaults:
    """RetryConfig 默认值契约."""

    @staticmethod
    def test_default_max_attempts() -> None:
        cfg = RetryConfig()
        expect_ge(cfg.max_attempts, 1, "max_attempts >= 1")

    @staticmethod
    def test_default_base_delay() -> None:
        cfg = RetryConfig()
        expect_ge(cfg.base_delay, 0.0, "base_delay >= 0")

    @staticmethod
    def test_default_max_delay() -> None:
        cfg = RetryConfig()
        expect_ge(cfg.max_delay, cfg.base_delay, "max_delay >= base_delay")


class TestCalculateDelayBoundaries:
    """calculate_delay 边界契约."""

    @staticmethod
    def test_delay_always_non_negative() -> None:
        """任何 attempt 的 delay 应为非负(可能受 jitter 影响为 0 附近)."""
        cfg = RetryConfig(base_delay=1.0, max_delay=30.0, jitter=0.0)
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            expect_ge(delay, 0.0, f"attempt={attempt} delay={delay} 应 >= 0")

    @staticmethod
    def test_zero_jitter_is_deterministic() -> None:
        """jitter=0 时,相同 attempt 的 delay 应完全相同."""
        cfg = RetryConfig(base_delay=2.0, max_delay=100.0, jitter=0.0, backoff_factor=2.0)
        for attempt in range(10):
            d1 = cfg.calculate_delay(attempt)
            d2 = cfg.calculate_delay(attempt)
            expect_true(
                abs(d1 - d2) < 1e-9,
                f"jitter=0 时 attempt={attempt} delay 应完全确定",
            )

    @staticmethod
    def test_positive_jitter_adds_variance() -> None:
        """jitter>0 时,多次调用同一 attempt 的 delay 应有差异(概率上)."""
        cfg = RetryConfig(base_delay=1.0, max_delay=100.0, jitter=0.5, backoff_factor=2.0)
        attempts = [cfg.calculate_delay(i) for i in range(100)]
        expect_true(
            len(set(attempts)) > 1,
            "jitter=0.5 时应有至少一种 variance",
        )

    @staticmethod
    def test_backoff_factor_exponential_growth_no_jitter() -> None:
        """jitter=0 时,delay 应精确指数增长."""
        cfg = RetryConfig(base_delay=1.0, max_delay=10000.0, jitter=0.0, backoff_factor=2.0)
        d0 = cfg.calculate_delay(0)
        d1 = cfg.calculate_delay(1)
        d2 = cfg.calculate_delay(2)
        expect_true(
            d1 > d0 and d2 > d1,
            f"指数退避: d0={d0} d1={d1} d2={d2}",
        )
        expect_true(
            abs(d1 - 2 * d0) < 1e-9 and abs(d2 - 4 * d0) < 1e-9,
            f"backoff_factor=2 时应为精确倍增: d1={d1} (expect 2*d0), d2={d2} (expect 4*d0)",
        )

    @staticmethod
    def test_delay_capped_by_max_delay_in_range() -> None:
        """有效退避范围内 delay 被 max_delay 截断(无 jitter 测试)."""
        cfg = RetryConfig(base_delay=1.0, max_delay=5.0, jitter=0.0, backoff_factor=2.0)
        # 计算中心值: base * factor^attempt, 与 max_delay 比较
        for attempt in range(10):
            delay = cfg.calculate_delay(attempt)
            # 因为 jitter=0, delay 就是 min(base * 2^attempt, max_delay)
            # 永远 <= max_delay
            expected = min(cfg.base_delay * (cfg.backoff_factor**attempt), cfg.max_delay)
            expect_true(
                abs(delay - expected) < 1e-9,
                f"attempt={attempt} delay={delay} 应等于 min(base*2^a, max)={expected}",
            )


__all__ = [
    "TestCalculateDelayBoundaries",
    "TestRetryConfigDefaults",
]
