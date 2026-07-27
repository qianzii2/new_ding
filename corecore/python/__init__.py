# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore Python 适配层

当 Rust 扩展可用时使用 Rust 后端以获得更高性能；
否则回退到纯 Python 实现，保证代码始终可运行。

设计原则：
- 若可用则导入 Rust 扩展
- 当 Rust 扩展不可用时回退到纯 Python 实现
- 任意后端下对外暴露的 API 保持一致
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import (
        # 类（Rust 导出不带 Py 前缀；别名去掉前缀以保持 API 一致）
        PyRuleEngine as _RustRuleEngine,
        PySlidingWindowRateLimiter as _RustRateLimiter,
        PyTokenBucketRateLimiter as _RustTokenBucket,
        PyIdempotencyStore as _RustIdempotencyStore,
        PyCircuitBreaker as _RustCircuitBreaker,
        PyCircuitBreakerRegistry as _RustCircuitBreakerRegistry,
        PyEnvelope as _RustEnvelope,
        # 辅助类（也需导出）
        PyMatchResult as _RustMatchResult,
        PyClaimResult as _RustClaimResult,
        PyRateLimitResult as _RustRateLimitResult,
        PyTokenBucketResult as _RustTokenBucketResult,
        PyCircuitState as _RustCircuitState,
        PyCircuitOpenError as _RustCircuitOpenError,
        # 工厂函数
        create_rule_engine,
        create_idempotency_store,
        create_rate_limiter,
        create_token_bucket,
        create_circuit_breaker,
        create_circuit_breaker_registry,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Any

# 若 Rust 可用则重新导出 Rust 类，否则回退到纯 Python 实现
if _RUST_AVAILABLE:
    RuleEngine = _RustRuleEngine
    IdempotencyStore = _RustIdempotencyStore
    RateLimiter = _RustRateLimiter
    TokenBucketRateLimiter = _RustTokenBucket
    CircuitBreaker = _RustCircuitBreaker
    CircuitBreakerRegistry = _RustCircuitBreakerRegistry
    Envelope = _RustEnvelope
    # 辅助类型
    MatchResult = _RustMatchResult
    ClaimResult = _RustClaimResult
    RateLimitResult = _RustRateLimitResult
    TokenBucketResult = _RustTokenBucketResult
    CircuitState = _RustCircuitState
    CircuitOpenError = _RustCircuitOpenError
    RUST_AVAILABLE = True
else:
    # Python 回退实现 - 不应在生产环境使用
    # 仅作为无 Rust 扩展时的兜底方案
    from corepkg.contracts.rule import (
        Rule as _PythonRule,
        TypeRule as _PythonTypeRule,
        KeywordRule as _PythonKeywordRule,
        RegexRule as _PythonRegexRule,
    )
    from corepkg.runtime.idempotency import InMemoryIdempotencyCache as _PythonIdempotency
    from corepkg.crosscutting.pillars.rate_limit import SlidingWindowRateLimiter as _PythonRateLimiter
    from corepkg.runtime.resilience import (
        CircuitBreaker as _PythonCircuitBreaker,
        CircuitState as _PythonCircuitState,
    )

    RuleEngine = None  # type: ignore[assignment]
    IdempotencyStore = _PythonIdempotency
    RateLimiter = _PythonRateLimiter
    TokenBucketRateLimiter = None  # type: ignore[assignment]
    CircuitBreaker = _PythonCircuitBreaker
    CircuitBreakerRegistry = None  # type: ignore[assignment]
    Envelope = None  # type: ignore[assignment]
    CircuitState = _PythonCircuitState
    # Python 回退中没有这些类型
    MatchResult = None  # type: ignore[assignment]
    ClaimResult = None  # type: ignore[assignment]
    RateLimitResult = None  # type: ignore[assignment]
    TokenBucketResult = None  # type: ignore[assignment]
    CircuitOpenError = None  # type: ignore[assignment]
    RUST_AVAILABLE = False


__all__ = [
    # 核心类
    "RuleEngine",
    "IdempotencyStore",
    "RateLimiter",
    "TokenBucketRateLimiter",
    "CircuitBreaker",
    "CircuitBreakerRegistry",
    "Envelope",
    # 辅助类型
    "MatchResult",
    "ClaimResult",
    "RateLimitResult",
    "TokenBucketResult",
    "CircuitState",
    "CircuitOpenError",
    "RUST_AVAILABLE",
    # 工厂函数
    "create_rule_engine",
    "create_idempotency_store",
    "create_rate_limiter",
    "create_token_bucket",
    "create_circuit_breaker",
    "create_circuit_breaker_registry",
]


def get_backend_info() -> dict[str, Any]:
    """获取当前后端的相关信息。"""
    return {
        "rust_available": _RUST_AVAILABLE,
        "backend": "rust" if _RUST_AVAILABLE else "python",
        "version": "0.2.0",
    }
