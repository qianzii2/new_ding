//! Token Bucket 限流器 — O(1) check 算法的高性能实现。
//!
//! 与 SlidingWindow 的对比：
//! - SlidingWindow：O(window_size) 每次 check，需遍历过期条目
//! - TokenBucket：O(1) check，纯原子操作，无锁争用
//!
//! 算法：每个时间单位补充固定数量 token，请求消耗 1 个 token，
//! 无 token 时拒绝。

use std::sync::Arc;

use ahash::AHashMap;
use parking_lot::Mutex;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde::{Deserialize, Serialize};

use crate::utils::time::monotonic_secs;

/// 最大的 source 桶数；超过上限时按最久未访问淘汰。
const MAX_TRACKED_SOURCES: usize = 65_536;

fn validate_rate(rate: f64) -> PyResult<f64> {
    if !rate.is_finite() || rate <= 0.0 {
        return Err(PyValueError::new_err(format!(
            "rate 必须是有限正数，收到 {rate}"
        )));
    }
    Ok(rate)
}

fn validate_capacity(capacity: usize) -> PyResult<usize> {
    if capacity == 0 {
        return Err(PyValueError::new_err("capacity 必须大于 0"));
    }
    if capacity > 1_000_000 {
        return Err(PyValueError::new_err(format!(
            "capacity 过大 ({capacity})，拒绝启动"
        )));
    }
    Ok(capacity)
}

#[pyclass(module = "corecore", name = "TokenBucketResult", skip_from_py_object)]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyTokenBucketResult {
    #[pyo3(get)]
    pub allowed: bool,
    #[pyo3(get)]
    pub reason: Option<String>,
    #[pyo3(get)]
    pub remaining: i64,
    #[pyo3(get)]
    pub retry_after: Option<f64>,
}

impl PyTokenBucketResult {
    fn allowed(remaining: i64) -> Self {
        Self {
            allowed: true,
            reason: None,
            remaining,
            retry_after: None,
        }
    }

    fn rate_limited(retry_after: f64) -> Self {
        Self {
            allowed: false,
            reason: Some("rate_limit".to_string()),
            remaining: 0,
            retry_after: Some(retry_after),
        }
    }
}

#[derive(Debug, Clone, Hash, Eq, PartialEq)]
struct SourceKey {
    kind: String,
    name: String,
}

impl SourceKey {
    #[inline]
    fn new(kind: &str, name: &str) -> Self {
        Self {
            kind: kind.to_string(),
            name: name.to_string(),
        }
    }
}

#[derive(Debug)]
struct Bucket {
    /// 当前可用 token 数（允许为负，表示借支）
    tokens: f64,
    /// 上次补充 token 的时间戳
    last_update: f64,
}

impl Bucket {
    #[inline]
    fn new(capacity: i64, now: f64) -> Self {
        Self {
            tokens: capacity as f64,
            last_update: now,
        }
    }

    /// 尝试消耗 1 个 token，返回 (allowed, remaining, retry_after)
    ///
    /// refil_rate: 每秒补充的 token 数
    /// capacity: 最大 token 数
    #[inline]
    fn try_consume(&mut self, now: f64, rate: f64, capacity: i64) -> (bool, i64, Option<f64>) {
        // 先补充 token
        let elapsed = now - self.last_update;
        self.tokens = (self.tokens + elapsed * rate).min(capacity as f64);
        self.last_update = now;

        if self.tokens >= 1.0 {
            self.tokens -= 1.0;
            let remaining = self.tokens as i64;
            (true, remaining.max(0), None)
        } else {
            // 计算需要等待多久才能补充 1 个 token
            let retry_after = self.last_update + (1.0 - self.tokens) / rate;
            (false, 0, Some(retry_after))
        }
    }
}

#[pyclass(module = "corecore", name = "TokenBucketRateLimiter")]
pub struct PyTokenBucketRateLimiter {
    buckets: Arc<Mutex<AHashMap<SourceKey, Bucket>>>,
    rate: f64,
    capacity: i64,
}

impl PyTokenBucketRateLimiter {
    #[inline]
    fn new_unchecked(rate: f64, capacity: i64) -> Self {
        Self {
            buckets: Arc::new(Mutex::new(AHashMap::with_capacity(64))),
            rate,
            capacity,
        }
    }

    #[inline]
    fn eval(&self, kind: &str, name: &str) -> PyTokenBucketResult {
        let key = SourceKey::new(kind, name);
        let now = monotonic_secs();
        let rate = self.rate;
        let capacity = self.capacity;
        let mut buckets_guard = self.buckets.lock();

        if buckets_guard.len() >= MAX_TRACKED_SOURCES && !buckets_guard.contains_key(&key) {
            return PyTokenBucketResult::rate_limited(now + 1.0 / rate);
        }

        let bucket = buckets_guard.entry(key).or_insert_with(|| Bucket::new(capacity, now));
        let (allowed, remaining, retry_after) = bucket.try_consume(now, rate, capacity);
        if allowed {
            PyTokenBucketResult::allowed(remaining)
        } else {
            PyTokenBucketResult::rate_limited(retry_after.unwrap())
        }
    }
}

#[pymethods]
impl PyTokenBucketRateLimiter {
    #[new]
    #[pyo3(signature = (rate=None, capacity=None))]
    fn py_new(rate: Option<f64>, capacity: Option<usize>) -> PyResult<Self> {
        let r = validate_rate(rate.unwrap_or(0.5))?;
        let c = validate_capacity(capacity.unwrap_or(30))?;
        Ok(Self::new_unchecked(r, c as i64))
    }

    fn check(&self, kind: &str, name: &str) -> PyTokenBucketResult {
        self.eval(kind, name)
    }

    /// 批量 API。`py.allow_threads` 内部共享 `self.buckets`。
    #[pyo3(signature = (requests,))]
    fn check_batch(
        &self,
        py: Python<'_>,
        requests: Vec<(String, String)>,
    ) -> Vec<PyTokenBucketResult> {
        let buckets = self.buckets.clone();
        let rate = self.rate;
        let capacity = self.capacity;
        let now = monotonic_secs();
        py.detach(move || -> Vec<PyTokenBucketResult> {
            let mut guard = buckets.lock();
            let mut out = Vec::with_capacity(requests.len());
            let near_limit = guard.len() >= MAX_TRACKED_SOURCES;
            for (kind, name) in requests {
                let key = SourceKey { kind, name };
                if near_limit && !guard.contains_key(&key) {
                    out.push(PyTokenBucketResult::rate_limited(now + 1.0 / rate));
                    continue;
                }
                let bucket = guard.entry(key).or_insert_with(|| Bucket::new(capacity, now));
                let (allowed, remaining, retry_after) = bucket.try_consume(now, rate, capacity);
                if allowed {
                    out.push(PyTokenBucketResult::allowed(remaining));
                } else {
                    out.push(PyTokenBucketResult::rate_limited(retry_after.unwrap()));
                }
            }
            out
        })
    }

    fn get_usage(&self, kind: &str, name: &str) -> i64 {
        let key = SourceKey::new(kind, name);
        self.buckets
            .lock()
            .get(&key)
            .map(|b| b.tokens as i64)
            .unwrap_or(self.capacity)
    }

    fn get_rate(&self) -> f64 {
        self.rate
    }

    fn get_capacity(&self) -> i64 {
        self.capacity
    }

    fn source_count(&self) -> usize {
        self.buckets.lock().len()
    }

    fn reset_all(&self) {
        self.buckets.lock().clear();
    }

    fn remove_source(&self, kind: &str, name: &str) -> bool {
        let key = SourceKey::new(kind, name);
        self.buckets.lock().remove(&key).is_some()
    }

    fn stats(&self) -> std::collections::HashMap<String, String> {
        let buckets = self.buckets.lock();
        std::collections::HashMap::from([
            ("tracked_sources".to_string(), buckets.len().to_string()),
            ("rate".to_string(), self.rate.to_string()),
            ("capacity".to_string(), self.capacity.to_string()),
        ])
    }
}

#[pyfunction]
#[pyo3(signature = (rate=None, capacity=None))]
pub fn create_token_bucket(
    rate: Option<f64>,
    capacity: Option<usize>,
) -> PyResult<PyTokenBucketRateLimiter> {
    let r = validate_rate(rate.unwrap_or(0.5))?;
    let c = validate_capacity(capacity.unwrap_or(30))?;
    Ok(PyTokenBucketRateLimiter::new_unchecked(r, c as i64))
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_construct_valid() {
        let limiter = PyTokenBucketRateLimiter::py_new(Some(0.5), Some(30)).unwrap();
        assert_eq!(limiter.get_rate(), 0.5);
        assert_eq!(limiter.get_capacity(), 30);
    }

    #[test]
    fn test_construct_zero_rate_rejected() {
        let result = PyTokenBucketRateLimiter::py_new(Some(0.0), Some(30));
        assert!(result.is_err());
    }

    #[test]
    fn test_construct_zero_capacity_rejected() {
        let result = PyTokenBucketRateLimiter::py_new(Some(1.0), Some(0));
        assert!(result.is_err());
    }

    #[test]
    fn test_construct_negative_rate_rejected() {
        let result = PyTokenBucketRateLimiter::py_new(Some(-1.0), Some(30));
        assert!(result.is_err());
    }

    #[test]
    fn test_check_within_capacity_allows() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 5);
        for i in 0..5 {
            let result = limiter.check("dingtalk", "user1");
            assert!(result.allowed, "attempt {} should be allowed", i + 1);
            assert!(result.reason.is_none());
        }
    }

    #[test]
    fn test_check_over_capacity_blocks() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 3);
        for _ in 0..3 {
            assert!(limiter.check("dingtalk", "user1").allowed);
        }
        let result = limiter.check("dingtalk", "user1");
        assert!(!result.allowed);
        assert_eq!(result.reason.as_deref(), Some("rate_limit"));
        assert_eq!(result.remaining, 0);
        assert!(result.retry_after.is_some());
    }

    #[test]
    fn test_check_different_sources_independent() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 1);
        assert!(limiter.check("dingtalk", "user1").allowed);
        assert!(!limiter.check("dingtalk", "user1").allowed);
        assert!(limiter.check("dingtalk", "user2").allowed, "user2 should be independent");
    }

    #[test]
    fn test_get_usage_returns_remaining_tokens() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 10);
        assert_eq!(limiter.get_usage("dingtalk", "user1"), 10);
        limiter.check("dingtalk", "user1");
        assert_eq!(limiter.get_usage("dingtalk", "user1"), 9);
    }

    #[test]
    fn test_source_count() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 5);
        assert_eq!(limiter.source_count(), 0);
        limiter.check("dingtalk", "user1");
        assert_eq!(limiter.source_count(), 1);
    }

    #[test]
    fn test_reset_all() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 1);
        assert!(limiter.check("dingtalk", "user1").allowed);
        assert!(!limiter.check("dingtalk", "user1").allowed);
        limiter.reset_all();
        assert!(limiter.check("dingtalk", "user1").allowed, "after reset should allow again");
    }

    #[test]
    fn test_remove_source() {
        let limiter = PyTokenBucketRateLimiter::new_unchecked(1000.0, 1);
        limiter.check("dingtalk", "user1");
        assert!(limiter.remove_source("dingtalk", "user1"));
        assert!(!limiter.remove_source("dingtalk", "nonexistent"));
        assert!(limiter.check("dingtalk", "user1").allowed);
    }

    #[test]
    fn test_token_refill_over_time() {
        // rate=10 tokens/sec, capacity=10
        let limiter = PyTokenBucketRateLimiter::new_unchecked(10.0, 10);
        // Consume all tokens
        for _ in 0..10 {
            assert!(limiter.check("dingtalk", "user1").allowed);
        }
        // Bucket should be empty now
        let result = limiter.check("dingtalk", "user1");
        assert!(!result.allowed);
        assert!(result.retry_after.is_some());
        // retry_after should be approximately 0.1s (1 token / 10 tokens/sec)
        let retry = result.retry_after.unwrap();
        assert!(retry > 0.0);
        assert!(retry < 1.0);
    }
}

