//! Corecore - 为 corepkg 提供的高性能 Rust 扩展。

pub mod circuit_breaker;
pub mod envelope;
pub mod envelope_builder;
pub mod flatbuffers_serde;
pub mod handler_matcher;
pub mod idempotency;
pub mod intent_orchestrator;
pub mod rate_limiter;
pub mod rule_engine;
pub mod token_bucket;
pub mod trace_serde;
pub mod ttl_cache;
pub mod utils;

use pyo3::prelude::*;

/// Python 模块入口。
///
/// 注意：这里导出的是 `Py*` 类名，但通过 `name = ...` 属性别名，让 Python
/// 适配层与测试可以 `from corecore import RuleEngine` 等不依赖 `Py` 前缀。
#[pymodule]
fn corecore(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<rule_engine::PyRuleEngine>()?;
    m.add_class::<rule_engine::PyMatchResult>()?;
    m.add_function(wrap_pyfunction!(rule_engine::create_rule_engine, m)?)?;

    m.add_class::<idempotency::PyIdempotencyStore>()?;
    m.add_class::<idempotency::PyClaimResult>()?;
    m.add_function(wrap_pyfunction!(idempotency::create_idempotency_store, m)?)?;

    m.add_class::<rate_limiter::PySlidingWindowRateLimiter>()?;
    m.add_class::<rate_limiter::PyRateLimitResult>()?;
    m.add_function(wrap_pyfunction!(rate_limiter::create_rate_limiter, m)?)?;

    m.add_class::<token_bucket::PyTokenBucketRateLimiter>()?;
    m.add_class::<token_bucket::PyTokenBucketResult>()?;
    m.add_function(wrap_pyfunction!(token_bucket::create_token_bucket, m)?)?;

    m.add_class::<circuit_breaker::PyCircuitBreaker>()?;
    m.add_class::<circuit_breaker::PyCircuitState>()?;
    m.add_class::<circuit_breaker::PyCircuitBreakerRegistry>()?;
    m.add_class::<circuit_breaker::PyCircuitOpenError>()?;
    m.add_function(wrap_pyfunction!(circuit_breaker::create_circuit_breaker, m)?)?;
    m.add_function(wrap_pyfunction!(
        circuit_breaker::create_circuit_breaker_registry,
        m
    )?)?;

    m.add_class::<envelope::PyEnvelope>()?;

    // FlatBuffers 序列化
    m.add_function(wrap_pyfunction!(flatbuffers_serde::envelope_to_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(flatbuffers_serde::bytes_to_envelope, m)?)?;
    m.add_function(wrap_pyfunction!(flatbuffers_serde::envelopes_to_bytes, m)?)?;
    m.add_function(wrap_pyfunction!(flatbuffers_serde::bytes_to_envelopes, m)?)?;

    // ttl_cache
    m.add_class::<ttl_cache::PyTtlCache>()?;
    m.add_class::<ttl_cache::PyCacheStats>()?;
    m.add_function(wrap_pyfunction!(ttl_cache::create_ttl_cache, m)?)?;
    m.add_function(wrap_pyfunction!(ttl_cache::cache_stats_dict, m)?)?;
    m.add_function(wrap_pyfunction!(ttl_cache::monotonic_seconds, m)?)?;

    // === P0-P2 加速: handler_matcher ===
    m.add_class::<handler_matcher::PyHandlerMatcher>()?;

    // === P0-P2 加速: intent_orchestrator ===
    m.add_class::<intent_orchestrator::PyIntentOrchestrator>()?;
    m.add_class::<intent_orchestrator::PyFanOutPlan>()?;

    // === P0-P2 加速: trace_serde ===
    m.add_function(wrap_pyfunction!(trace_serde::encode_intents, m)?)?;
    m.add_function(wrap_pyfunction!(trace_serde::encode_send_result, m)?)?;
    m.add_class::<trace_serde::PyTraceWriter>()?;

    // === P0-P2 加速: envelope_builder ===
    m.add_class::<envelope_builder::PyDingtalkMessageParser>()?;
    m.add_class::<envelope_builder::PyErpMessageParser>()?;
    m.add_class::<envelope_builder::PyParsedEnvelope>()?;

    Ok(())
}
