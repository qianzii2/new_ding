# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TokenBucketRateLimiter 单元测试 + P0-1 apply_config 字段分离回归.

历史 bug (P0-1):
    ``apply_config(rate=...)`` 错误把 ``rate`` (float token/s) 写到
    ``self._capacity`` 字段, 让 ``capacity`` 的语义完全被冲掉.

修复:
    - ``rate`` → ``self._rate`` (float).
    - ``capacity`` → ``self._capacity`` (int).
    - 同时若有 Rust setter, 立即同步下发.

模块本身依赖 Rust corecore 扩展, 因此 ``TokenBucketRateLimiter.__init__``
可能因 corecore 缺失而抛 ImportError, 在这种情况下整文件 skip.
"""

from __future__ import annotations

import importlib.util

import pytest

from tests.unit.corepkg.asserts import expect_equal, expect_true

# 必须先尝试导入; 失败则整文件 skip.
_corecore_available = importlib.util.find_spec("corecore") is not None
pytestmark = pytest.mark.skipif(
    not _corecore_available,
    reason="corecore Rust 扩展未编译, TokenBucketRateLimiter 不可用",
)


@pytest.fixture
def limiter() -> "TokenBucketRateLimiter":
    """每次新建一个独立 limiter, 默认 rate=0.5, capacity=30."""
    from corepkg.crosscutting.pillars.token_bucket import (
        TokenBucketRateLimiter,
    )

    return TokenBucketRateLimiter(rate=0.5, capacity=30)


# ---------------------------------------------------------------------------
# P0-1: apply_config rate 与 capacity 字段分离
# ---------------------------------------------------------------------------


class _TestP0TokenBucketApplyConfig:
    """P0-1: rate 不应被写入 capacity 字段, 反之亦然."""

    @staticmethod
    def test_apply_config_rate_does_not_overwrite_capacity(
        limiter: "TokenBucketRateLimiter",
    ) -> None:
        """仅更新 rate 不应碰 capacity."""
        original_capacity = limiter._capacity
        original_rate = limiter._rate

        limiter.apply_config(rate=1.0)

        expect_equal(
            limiter._capacity,
            original_capacity,
            "rate 变更不应影响 _capacity (P0-1 修复必须)",
        )
        expect_equal(
            limiter._rate,
            1.0,
            "rate 应更新为 1.0",
        )
        expect_true(
            limiter._capacity is not original_rate,
            "_capacity 与 _rate 应是不同的字段 (不是 alias)",
        )

    @staticmethod
    def test_apply_config_capacity_does_not_overwrite_rate(
        limiter: "TokenBucketRateLimiter",
    ) -> None:
        """仅更新 capacity 不应碰 rate."""
        limiter.apply_config(rate=1.5)  # 先改 rate
        rate_now = limiter._rate
        limiter.apply_config(capacity=50)

        expect_equal(limiter._capacity, 50, "capacity 应更新为 50")
        expect_equal(
            limiter._rate,
            rate_now,
            "capacity 变更不应影响 _rate",
        )

    @staticmethod
    def test_apply_config_both_simultaneously(
        limiter: "TokenBucketRateLimiter",
    ) -> None:
        """同时传 rate + capacity, 必须精确写入对应字段."""
        limiter.apply_config(rate=2.0, capacity=10)
        expect_equal(limiter._capacity, 10, "capacity 应更新为 10")
        expect_equal(limiter._rate, 2.0, "rate 应更新为 2.0")

    @staticmethod
    def test_apply_config_invokes_rust_setters_if_available(
        limiter: "TokenBucketRateLimiter",
    ) -> None:
        """Rust 端有 ``set_rate`` / ``set_capacity`` 时, apply_config 必须调用.

        关于 ``type_ = type(limiter._impl)``: Rust PyObject 默认拒绝
        attribute 赋值, 但 ``type(obj)`` 返回的类对象上的属性赋值是合法的.
        因此这里改 type 层属性, 模拟 "corecore 暴露了 set_rate / set_capacity".

        ``try/finally delattr`` 必须, 否则跨测试用例会污染 type 层属性.
        这是本测试的非显然 trick, 已在 P0-1 修复 PR review 阶段确认无更简表达,
        因此 (A 类原则: 减少抽象胜于减少重复) 保留 2 处显式样板而不是抽
        conftest fixture.
        """
        from unittest.mock import MagicMock

        mock_set_rate = MagicMock()
        mock_set_capacity = MagicMock()

        type_ = type(limiter._impl)
        type_.set_rate = mock_set_rate  # type: ignore[attr-defined]
        type_.set_capacity = mock_set_capacity  # type: ignore[attr-defined]
        try:
            limiter.apply_config(rate=1.5, capacity=42)
            mock_set_rate.assert_called_once_with(1.5)
            mock_set_capacity.assert_called_once_with(42)
        finally:
            delattr(type_, "set_rate")
            delattr(type_, "set_capacity")


TestP0TokenBucketApplyConfig = _TestP0TokenBucketApplyConfig


__all__ = [
    "TestP0TokenBucketApplyConfig",
]
