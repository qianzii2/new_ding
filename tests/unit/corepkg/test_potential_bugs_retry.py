# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``RetryConfig.calculate_delay`` 边界契约回归测试.

这些测试在 ``tests/contract/corepkg/test_retry_config_math_contract.py`` 之上
补一刀: **jitter>0 时**延迟是否仍被 ``max_delay`` 硬封顶? 现有契约测试
只覆盖了 ``jitter=0`` 场景, 留下一个潜在的边界 bug:
``delay = min(base * factor^attempt, max_delay)`` 后又加 ``±jitter_range``,
当 ``delay == max_delay`` 时正 jitter 可使返回值突破 ``max_delay``.

Tests:
- :class:`TestRetryDelayWithJitter` — jitter>0 时延迟上界
- :class:`TestRetryDelayWithNegativeJitter` — jitter>0 时延迟下界
- :class:`TestRetryDelayAttemptBounds` — 极小 attempt 不应 clamp 到 min_interval
- :class:`TestRetryDelayExtremes` — 极端 attempt 与 max_delay 关系

如果当前实现有 bug (jitter 突破 max_delay 上限), 这组测试会失败, 这正是
"动态发现潜在问题" 的目的. 修代码时, 先把测试改成 ``xfail``, 修完拿掉.
"""

from __future__ import annotations

from corepkg.runtime.resilience import RetryConfig
from tests.unit.corepkg.asserts import (
    expect_ge,
    expect_le,
    expect_true,
)


class TestRetryDelayWithJitter:
    """jitter > 0 时, delay 是否仍遵守 max_delay 上限契约.

    当前实现 ``return delay + uniform(-jitter_range, jitter_range)`` 在
    ``delay == max_delay`` 时会让正 jitter 突破上限, 算 bug. 验证用统计
    + 数学解析结合: 跑 N 次同 attempt 抽样, 任何一次超 max_delay 即失败.
    """

    @staticmethod
    def test_positive_jitter_does_not_break_max_delay() -> None:
        """attempt 足够大, delay 已被 max_delay 截断, 加 jitter 也不应越界.

        base=1.0, max_delay=30.0, backoff_factor=2.0, attempt=10:
        base * 2**10 = 1024, 已饱和 max_delay=30.0; jitter_range = 30*0.3 = 9.0.
        当前实现: 30 + uniform(-9, 9) ∈ [21, 39], **39 > 30** 突破上限.
        """
        cfg = RetryConfig(
            base_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            jitter=0.3,
        )
        # 1000 次抽样, 任何一次越界即失败 (因为 range [-9, +9] 长度 18,
        # +9 占整体 50%, 概率 1-(0.5)^1000 ≈ 1.0).
        for i in range(1000):
            d = cfg.calculate_delay(10)
            expect_le(
                d,
                cfg.max_delay,
                f"jitter>0 时 delay={d} 不应超过 max_delay={cfg.max_delay} (iter={i})",
            )

    @staticmethod
    def test_positive_jitter_does_not_break_max_delay_under_lower_jitter() -> None:
        """jitter=0.1 + max_delay=5.0, 抽样检测上界.

        base=1.0, attempt=10, delay = min(1024, 5) = 5.0, jitter_range = 0.5.
        range [4.5, 5.5] 中 5.5 > 5.0 突破上限. 同样概率极高.
        """
        cfg = RetryConfig(
            base_delay=1.0,
            max_delay=5.0,
            backoff_factor=2.0,
            jitter=0.1,
        )
        for i in range(1000):
            d = cfg.calculate_delay(10)
            expect_le(
                d,
                cfg.max_delay,
                f"jitter=0.1 时 delay={d} 不应超过 max_delay={cfg.max_delay} (iter={i})",
            )


class TestRetryDelayWithNegativeJitter:
    """jitter > 0 时, delay 下界 (应 >= 0)."""

    @staticmethod
    def test_delay_never_negative() -> None:
        """jitter 范围下限不能让 delay < 0 (delay 起点已 max(0, ...))."""
        cfg = RetryConfig(
            base_delay=0.01,
            max_delay=10.0,
            backoff_factor=2.0,
            jitter=0.9,  # 大 jitter 试图压负
        )
        for _ in range(500):
            d = cfg.calculate_delay(0)
            expect_ge(d, 0.0, f"delay={d} 不应为负")


class TestRetryDelayAttemptBounds:
    """attempt=0 (首次失败) 应直接走 base_delay, 不应 clamp 到 min_interval."""

    @staticmethod
    def test_attempt_zero_jitter_zero_deterministic() -> None:
        cfg = RetryConfig(
            base_delay=0.5,
            max_delay=30.0,
            backoff_factor=2.0,
            jitter=0.0,
        )
        d = cfg.calculate_delay(0)
        expect_true(
            abs(d - 0.5) < 1e-9,
            f"attempt=0 jitter=0 应 = base_delay, got {d}",
        )

    @staticmethod
    def test_attempt_zero_around_base() -> None:
        cfg = RetryConfig(
            base_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            jitter=0.3,
        )
        for _ in range(200):
            d = cfg.calculate_delay(0)
            expect_ge(d, 0.7, f"attempt=0 jitter=0.3: 下界 = base * (1-jitter) = 0.7, got {d}")


class TestRetryDelayExtremes:
    """极端 attempt + jitter 的组合仍然遵守 max_delay 上限."""

    @staticmethod
    def test_attempt_huge_jitter_zero() -> None:
        """attempt=1000, jitter=0: delay 必 = max_delay."""
        cfg = RetryConfig(
            base_delay=1.0,
            max_delay=30.0,
            backoff_factor=2.0,
            jitter=0.0,
        )
        d = cfg.calculate_delay(1000)
        expect_true(
            abs(d - 30.0) < 1e-9,
            f"jitter=0 大 attempt 应被 max_delay 截断到 30.0, got {d}",
        )

    @staticmethod
    def test_jitter_violation_statistical() -> None:
        """jitter=0.5 + max_delay=10 + 大量抽样: 至少有一次突破上界即说明 bug.

        base=1.0, attempt=10, delay = min(1024, 10) = 10.0
        jitter_range = 5.0, range [5.0, 15.0] 中 15 > 10, 突破概率 50% per sample.
        200 次抽样不突破概率 ≈ 2^-200 ≈ 0. 任何一次突破即 bug.
        """
        cfg = RetryConfig(
            base_delay=1.0,
            max_delay=10.0,
            backoff_factor=2.0,
            jitter=0.5,
        )
        max_seen = 0.0
        for _ in range(200):
            d = cfg.calculate_delay(10)
            if d > max_seen:
                max_seen = d
        expect_le(
            max_seen,
            cfg.max_delay,
            f"jitter=0.5 时 200 次抽样最大 delay={max_seen} 不应超 max_delay={cfg.max_delay}",
        )


__all__ = [
    "TestRetryDelayAttemptBounds",
    "TestRetryDelayExtremes",
    "TestRetryDelayWithJitter",
    "TestRetryDelayWithNegativeJitter",
]
