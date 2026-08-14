# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""corecore.__all__ 契约测试.

验证 corecore 模块 __all__ 符号可解析、与 lib.rs 导出对齐。
"""

from __future__ import annotations

import pytest

from tests.contract.asserts import expect_true

pytestmark = pytest.mark.contract


class TestCorecoreAllContract:
    """corecore 模块 __all__ 契约验证."""

    @staticmethod
    def test_corecore_has_all() -> None:
        """Corecore 应该有 __all__."""
        import corecore

        expect_true(hasattr(corecore, "__all__"), "corecore 应该有 __all__")

    @staticmethod
    def test_corecore_all_resolves() -> None:
        """corecore.__all__ 中的每个符号都应可解析."""
        import corecore

        missing: list[str] = []
        for name in corecore.__all__:
            if not hasattr(corecore, name):
                missing.append(name)
        expect_true(
            not missing,
            f"corecore.__all__ 中存在不可解析符号: {missing}",
        )

    @staticmethod
    def test_corecore_expected_exports() -> None:
        """验证 lib.rs 中声明的完整导出都在 corecore.__all__ 中."""
        import corecore

        # lib.rs 中通过 add_class / wrap_pyfunction 导出的完整符号清单,
        # 与 corecore.__all__ 对齐. 新增/删除 Rust 导出时须同步更新此处,
        # 否则本契约会漏检 (历史教训: 曾长期缺 HandlerMatcher 等 14 个符号).
        expected = {
            "RuleEngine",
            "MatchResult",
            "create_rule_engine",
            "IdempotencyStore",
            "ClaimResult",
            "create_idempotency_store",
            "SlidingWindowRateLimiter",
            "RateLimitResult",
            "create_rate_limiter",
            "TokenBucketRateLimiter",
            "TokenBucketResult",
            "create_token_bucket",
            "CircuitBreaker",
            "CircuitState",
            "CircuitBreakerRegistry",
            "CircuitOpenError",
            "create_circuit_breaker",
            "create_circuit_breaker_registry",
            "HandlerMatcher",
            "IntentOrchestrator",
            "FanOutPlan",
            "TtlCache",
            "CacheStats",
            "create_ttl_cache",
            "cache_stats_dict",
            "monotonic_seconds",
            "encode_intents",
            "encode_send_result",
            "TraceWriter",
            "DingtalkMessageParser",
            "ErpMessageParser",
            "ParsedEnvelope",
        }
        for name in expected:
            expect_true(
                hasattr(corecore, name),
                f"corecore 缺少 {name} (lib.rs 导出)",
            )


__all__ = [
    "TestCorecoreAllContract",
]
