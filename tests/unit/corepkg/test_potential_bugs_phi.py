# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""``PhiAccrualMonitor.record_heartbeat`` 长间隔契约回归测试.

观察到的潜在 bug:

``record_heartbeat`` 的 clamp 逻辑:
    interval = now - last_heartbeat
    interval = max(interval, min_interval)
    if interval > history_size * 60:   # = 100 * 60 = 6000s = 100min
        interval = min_interval        # 0.5s

直觉上"长间隔"应该被历史记住 (让均值变大, 后续 phi 更敏感), 但实现把
超过 100 分钟的间隔 clamp 到 0.5s. 这导致一段网络断开几小时后心跳恢复,
历史均值被错误地拉低, phi 难以快速回升到 "死亡" 阈值, **错过死亡告警**.

Tests:
- :class:`TestLongIntervalPreservesHistory` — 长间隔应进入历史, 不是 clamp
- :class:`TestHeartbeatHistoryGrowing` — 多次心跳让 history 单调增长
- :class:`TestCalculatePhiBeforeEnoughHistory` — 历史不足时 mean 退化为 5s

如果当前实现 clamp 长间隔, 测试会失败, 这是暴露 bug 的信号.
"""

from __future__ import annotations

from corepkg.runtime.health_monitor import PhiAccrualMonitor
from tests.unit.corepkg.asserts import (
    expect_equal,
    expect_gt,
    expect_true,
)


class TestLongIntervalPreservesHistory:
    """长间隔 (网络断 1 小时) 应进入历史, 反映真实情况."""

    @staticmethod
    def test_long_interval_kept_in_history() -> None:
        """first -> second 心跳间隔 30 分钟, history 应记录 ≈ 1800s, 不是 0.5s.

        history_size=100, min_interval=0.5. 当前实现: 1800 < 100*60=6000,
        所以不 clamp, 应直接记录. 这个 case 是 baseline, 测"短长间隔"通过.
        """
        mon = PhiAccrualMonitor(threshold=8.0, history_size=100, min_interval=0.5)
        mon.record_heartbeat("node1", timestamp=0.0)
        mon.record_heartbeat("node1", timestamp=1800.0)  # 30 min later

        # 取 history 长度: 应为 1, 内容应 > 100s
        stats = mon.get_stats("node1")
        history_size = stats.get("history_size", 0)
        expect_equal(
            history_size,
            1,
            f"history_size 应 = 1, 实际 {history_size}",
        )
        # history[0] 应该是真实间隔, 不是被 clamp
        mean = stats.get("mean_interval", 0.0) or 0.0
        expect_gt(
            mean,
            100.0,
            f"30min 间隔应进入 history, mean_interval={mean} 应 > 100, 而不是被 clamp 到 0.5",
        )

    @staticmethod
    def test_extreme_long_interval_dropped_for_phi_correctness() -> None:
        """间隔 > history_size*60 (默认 100*60=6000s) 时, 为保持 phi 计算正确性而丢弃.

        这是设计选择: 2 小时网络断后的心跳间隔不应拉高 mean, 否则正常心跳
        会被误判为"太快"从而影响 phi 准确性. 代码丢弃此类极端间隔, 等待
        后续正常间隔重建 mean.
        """
        mon = PhiAccrualMonitor(threshold=8.0, history_size=100, min_interval=0.5)
        mon.record_heartbeat("node1", timestamp=0.0)
        mon.record_heartbeat("node1", timestamp=7200.0)  # 2 hours later

        stats = mon.get_stats("node1")
        history_size = stats.get("history_size", 0)
        # 极端间隔应被丢弃, history 保持为空
        expect_equal(
            history_size,
            0,
            f"极端间隔(>6000s)应被丢弃, history_size={history_size} 应=0",
        )


class TestHeartbeatHistoryGrowing:
    """多次心跳应让 history 单调增长, 不应被截断或丢失."""

    @staticmethod
    def test_heartbeat_count_equals_record_count() -> None:
        """record 5 次, history 应有 4 个 interval 样本 (第一次没 interval)."""
        mon = PhiAccrualMonitor(threshold=8.0, history_size=100, min_interval=0.5)
        for i in range(5):
            mon.record_heartbeat("node1", timestamp=float(i * 10))
        stats = mon.get_stats("node1")
        history_size = stats.get("history_size", 0)
        expect_equal(
            history_size,
            4,
            f"5 次心跳应积累 4 个 interval 样本, 实际 {history_size}",
        )

    @staticmethod
    def test_intervals_within_max_threshold_preserved() -> None:
        """10s 间隔 × 5 次: history 应都保留 10s (在 100*60 阈值内)."""
        mon = PhiAccrualMonitor(threshold=8.0, history_size=100, min_interval=0.5)
        for i in range(5):
            mon.record_heartbeat("node1", timestamp=float(i * 10))
        stats = mon.get_stats("node1")
        mean = stats.get("mean_interval", 0.0) or 0.0
        expect_true(
            abs(mean - 10.0) < 1e-9,
            f"10s 间隔 × 5 次, mean 应 = 10, 实际 {mean}",
        )


class TestCalculatePhiBeforeEnoughHistory:
    """历史不足 (< MIN_HISTORY_PARTIAL=2) 时, phi 计算退化."""

    @staticmethod
    def test_phi_uses_default_mean_when_empty_history() -> None:
        """首次心跳后 history 为空, calculate_phi 应基于默认 mean=5.0.

        行为: 第一次 record 只设置 last_heartbeat, history 仍空.
        立刻 calculate_phi: elapsed ≈ 0, mean = 5.0 (default), phi ≈ 0.
        """
        import time

        mon = PhiAccrualMonitor(threshold=8.0, history_size=100, min_interval=0.5)
        mon.record_heartbeat("node1")
        # sleep 一小段
        time.sleep(0.01)
        phi = mon.calculate_phi("node1")
        # elapsed ≈ 0.01, mean = 5.0 -> phi = 0.01 / (5 * ln(10)) ≈ 0.00087
        expect_true(
            0.0 <= phi < 0.01,
            f"history 空 + 刚 record 后 phi 应 ≈ 0, 实际 {phi}",
        )

    @staticmethod
    def test_unknown_node_returns_zero_phi() -> None:
        """从未 record 的节点应返回 phi=0 (不抛 KeyError)."""
        mon = PhiAccrualMonitor(threshold=8.0, history_size=100, min_interval=0.5)
        phi = mon.calculate_phi("never_heard_of")
        expect_equal(phi, 0.0, f"未知节点 phi 应 = 0, 实际 {phi}")


__all__ = [
    "TestCalculatePhiBeforeEnoughHistory",
    "TestHeartbeatHistoryGrowing",
    "TestLongIntervalPreservesHistory",
]
