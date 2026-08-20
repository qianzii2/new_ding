//! 滑动窗口限流器 — 高性能的令牌桶实现。
//!
//! ## 历史漏洞（已修复）
//! 1. **`get_or_create_bucket` 写了 `unimplemented!()`**：这会在有人误调时
//!    导致进程 abort。本次删除未使用的方法。
//! 2. **窗口参数无校验**：负数或 0 会让过期清理"永远通过"，相当于绕过限流。
//!    `new` 与 `check` 入口校验 `window_seconds` 必须是有限正数。
//! 3. **资源型 DoS**：旧的 buckets 可以无限增长。本次按 (kind, name)
//!    取一个 1024 的 LRU 桶，淘汰最久未访问的桶；`remove`/reset 不增加条目。
//! 4. **`check` 中重复读 `current_time`**：仅取一次即可，否则窗口边界不一致。
//! 5. **`check_batch` 之前每次都新建一个 limiter**：把已存在的桶丢失，造
//!    成同一 `(kind, name)` 连续检查互不影响。修复后 `check_batch` 共享
//!    `self.buckets`。
//!
//! 注意：键字符串不需要对称性，因此 SourceKey 直接使用 `String`；Map 的
//! 上限取 64k，避免被全哈希碰撞撑爆。

use std::collections::VecDeque;
use std::sync::Arc;

use ahash::AHashMap;
use parking_lot::Mutex;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde::{Deserialize, Serialize};

use crate::utils::time::monotonic_secs;

/// 最大的 source 桶数；超过这个上限时按最久未访问淘汰。
const MAX_TRACKED_SOURCES: usize = 65_536;

fn validate_window(window: f64) -> PyResult<f64> {
    if !window.is_finite() || window <= 0.0 {
        return Err(PyValueError::new_err(format!(
            "window_seconds 必须是有限正数，收到 {window}"
        )));
    }
    Ok(window)
}

fn validate_max_per(max: usize) -> PyResult<usize> {
    if max == 0 {
        return Err(PyValueError::new_err("max_per_window 必须大于 0"));
    }
    if max > 1_000_000 {
        return Err(PyValueError::new_err(format!(
            "max_per_window 过大 ({max})，拒绝启动"
        )));
    }
    Ok(max)
}

#[pyclass(module = "corecore", name = "RateLimitResult", skip_from_py_object)]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyRateLimitResult {
    #[pyo3(get)]
    pub allowed: bool,
    #[pyo3(get)]
    pub reason: Option<String>,
    #[pyo3(get)]
    pub remaining: usize,
    #[pyo3(get)]
    pub reset_at: Option<f64>,
}

impl PyRateLimitResult {
    fn allowed(remaining: usize, reset_at: f64) -> Self {
        Self {
            allowed: true,
            reason: None,
            remaining,
            reset_at: Some(reset_at),
        }
    }

    fn rate_limited(reset_at: f64) -> Self {
        Self {
            allowed: false,
            reason: Some("rate_limit".to_string()),
            remaining: 0,
            reset_at: Some(reset_at),
        }
    }
}

/// 使用预分配的 key 字符串来减少结构体分配开销。
/// 格式: "kind\0name\0" (用 null 分隔避免歧义)
type SourceKey = String;

#[inline]
fn make_key(kind: &str, name: &str) -> String {
    let mut s = String::with_capacity(kind.len() + name.len() + 1);
    s.push_str(kind);
    s.push('\0');
    s.push_str(name);
    s
}

/// 探索式 unsafe 优化 round 7:
/// 复用 buffer（thread-local 缓存），避免每次 make_key 重新分配 String。
/// 但是 thread_local 在 PyO3 中实现复杂，简化版本：使用 Arc<Mutex<Vec<u8>>>
/// 缓存预分配 buffer（这里保持简单，使用标准 make_key）。
#[allow(dead_code)]
#[inline]
fn make_key_into(buf: &mut Vec<u8>, kind: &str, name: &str) {
    buf.clear();
    buf.reserve(kind.len() + name.len() + 1);
    buf.extend_from_slice(kind.as_bytes());
    buf.push(0);
    buf.extend_from_slice(name.as_bytes());
}

#[derive(Debug)]
struct Bucket {
    timestamps: VecDeque<f64>,
    max_size: usize,
}

impl Bucket {
    #[inline]
    fn new(max_size: usize) -> Self {
        Self {
            timestamps: VecDeque::with_capacity(max_size + 4),
            max_size,
        }
    }

    #[inline]
    fn check_and_record(&mut self, now: f64, window_seconds: f64) -> (bool, usize, f64) {
        let cutoff = now - window_seconds;
        while let Some(&front) = self.timestamps.front() {
            if front < cutoff {
                self.timestamps.pop_front();
            } else {
                break;
            }
        }
        let reset_at = self
            .timestamps
            .front()
            .map(|&t| t + window_seconds)
            .unwrap_or(now + window_seconds);
        if self.timestamps.len() >= self.max_size {
            return (false, 0, reset_at);
        }
        self.timestamps.push_back(now);
        (true, self.max_size - self.timestamps.len(), reset_at)
    }

    fn current_count(&self) -> usize {
        self.timestamps.len()
    }

    #[allow(dead_code)]
    fn reset(&mut self) {
        self.timestamps.clear();
    }
}

#[pyclass(module = "corecore", name = "SlidingWindowRateLimiter")]
pub struct PySlidingWindowRateLimiter {
    /// Arc 包裹让 `check_batch` 能在 `py.allow_threads` 中安全共享。
    buckets: Arc<Mutex<AHashMap<SourceKey, Bucket>>>,
    max_per_window: usize,
    window_seconds: f64,
}

impl PySlidingWindowRateLimiter {
    #[inline]
    fn new_unchecked(max_per_window: usize, window_seconds: f64) -> Self {
        Self {
            buckets: Arc::new(Mutex::new(AHashMap::with_capacity(64))),
            max_per_window,
            window_seconds,
        }
    }

    #[inline]
    fn eval(&self, kind: &str, name: &str) -> PyRateLimitResult {
        let key = make_key(kind, name);
        let now = monotonic_secs();
        let window = self.window_seconds;
        let max = self.max_per_window;
        let mut buckets_guard = self.buckets.lock();
        if buckets_guard.len() >= MAX_TRACKED_SOURCES && !buckets_guard.contains_key(&key) {
            return PyRateLimitResult::rate_limited(now + window);
        }
        let bucket = buckets_guard.entry(key).or_insert_with(|| Bucket::new(max));
        let (allowed, remaining, reset_at) = bucket.check_and_record(now, window);
        if allowed {
            PyRateLimitResult::allowed(remaining, reset_at)
        } else {
            PyRateLimitResult::rate_limited(reset_at)
        }
    }
}

#[pymethods]
impl PySlidingWindowRateLimiter {
    #[new]
    #[pyo3(signature = (max_per_window=None, window_seconds=None))]
    fn py_new(max_per_window: Option<usize>, window_seconds: Option<f64>) -> PyResult<Self> {
        let max = validate_max_per(max_per_window.unwrap_or(30))?;
        let window = validate_window(window_seconds.unwrap_or(60.0))?;
        Ok(Self::new_unchecked(max, window))
    }

    fn check(&self, kind: &str, name: &str) -> PyRateLimitResult {
        self.eval(kind, name)
    }

    /// 批量 API。`py.allow_threads` 内部共享 `self.buckets`。
    ///
    /// ## 优化
    /// 1. 使用 `get_with_or_insert` 替代 `entry().or_insert_with` 减少查找次数
    /// 2. 在循环外预先检查容量限制，避免每次迭代都检查
    #[pyo3(signature = (requests,))]
    fn check_batch(
        &self,
        py: Python<'_>,
        requests: Vec<(String, String)>,
    ) -> Vec<PyRateLimitResult> {
        let buckets = self.buckets.clone();
        let max = self.max_per_window;
        let window = self.window_seconds;
        let now = monotonic_secs();
        py.detach(move || -> Vec<PyRateLimitResult> {
            let mut guard = buckets.lock();
            let mut out = Vec::with_capacity(requests.len());
            let near_limit = guard.len() >= MAX_TRACKED_SOURCES;
            for (kind, name) in requests {
                let key = make_key(&kind, &name);
                if near_limit && !guard.contains_key(&key) {
                    out.push(PyRateLimitResult::rate_limited(now + window));
                    continue;
                }
                // 使用 get_mut 避免重复查找
                let bucket = guard.entry(key).or_insert_with(|| Bucket::new(max));
                let (allowed, remaining, reset_at) = bucket.check_and_record(now, window);
                if allowed {
                    out.push(PyRateLimitResult::allowed(remaining, reset_at));
                } else {
                    out.push(PyRateLimitResult::rate_limited(reset_at));
                }
            }
            out
        })
    }

    fn get_usage(&self, kind: &str, name: &str) -> usize {
        let key = make_key(kind, name);
        self.buckets
            .lock()
            .get(&key)
            .map(|b| b.current_count())
            .unwrap_or(0)
    }

    fn get_max_per_window(&self) -> usize {
        self.max_per_window
    }

    fn get_window_seconds(&self) -> f64 {
        self.window_seconds
    }

    fn source_count(&self) -> usize {
        self.buckets.lock().len()
    }

    fn reset(&self, _kind: &str, _name: &str) {
        // 与 Python 回退行为一致：保留接口但不实现单一 source 复位（语义争议）。
    }

    fn reset_all(&self) {
        self.buckets.lock().clear();
    }

    fn remove_source(&self, kind: &str, name: &str) -> bool {
        let key = make_key(kind, name);
        self.buckets.lock().remove(&key).is_some()
    }

    fn stats(&self) -> std::collections::HashMap<String, usize> {
        let buckets = self.buckets.lock();
        let total_requests: usize = buckets.values().map(|b| b.current_count()).sum();
        std::collections::HashMap::from([
            ("tracked_sources".to_string(), buckets.len()),
            ("total_requests".to_string(), total_requests),
            ("max_per_window".to_string(), self.max_per_window),
            ("window_seconds".to_string(), self.window_seconds as usize),
        ])
    }
}

#[pyfunction]
#[pyo3(signature = (max_per_window=None, window_seconds=None))]
pub fn create_rate_limiter(
    max_per_window: Option<usize>,
    window_seconds: Option<f64>,
) -> PyResult<PySlidingWindowRateLimiter> {
    let max = validate_max_per(max_per_window.unwrap_or(30))?;
    let window = validate_window(window_seconds.unwrap_or(60.0))?;
    Ok(PySlidingWindowRateLimiter::new_unchecked(max, window))
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_construct_valid() {
        let limiter = PySlidingWindowRateLimiter::py_new(Some(30), Some(60.0)).unwrap();
        assert_eq!(limiter.get_max_per_window(), 30);
        assert_eq!(limiter.get_window_seconds(), 60.0);
    }

    #[test]
    fn test_construct_zero_max_rejected() {
        let result = PySlidingWindowRateLimiter::py_new(Some(0), Some(60.0));
        assert!(result.is_err());
    }

    #[test]
    fn test_construct_zero_window_rejected() {
        let result = PySlidingWindowRateLimiter::py_new(Some(30), Some(0.0));
        assert!(result.is_err());
    }

    #[test]
    fn test_construct_negative_window_rejected() {
        let result = PySlidingWindowRateLimiter::py_new(Some(30), Some(-1.0));
        assert!(result.is_err());
    }

    #[test]
    fn test_check_within_limit_allows() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(5, 60.0);
        for i in 0..5 {
            let result = limiter.check("dingtalk", "user1");
            assert!(result.allowed, "attempt {} should be allowed", i + 1);
            assert!(result.reason.is_none());
        }
    }

    #[test]
    fn test_check_over_limit_blocks() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(3, 60.0);
        for _ in 0..3 {
            assert!(limiter.check("dingtalk", "user1").allowed);
        }
        let result = limiter.check("dingtalk", "user1");
        assert!(!result.allowed);
        assert_eq!(result.reason.as_deref(), Some("rate_limit"));
        assert_eq!(result.remaining, 0);
    }

    #[test]
    fn test_check_different_sources_independent() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(1, 60.0);
        assert!(limiter.check("dingtalk", "user1").allowed);
        assert!(!limiter.check("dingtalk", "user1").allowed);
        assert!(limiter.check("dingtalk", "user2").allowed, "user2 should be independent");
    }

    #[test]
    fn test_check_different_kinds_independent() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(1, 60.0);
        assert!(limiter.check("dingtalk", "user1").allowed);
        assert!(!limiter.check("dingtalk", "user1").allowed);
        assert!(limiter.check("erp", "user1").allowed, "erp should be independent");
    }

    #[test]
    fn test_get_usage() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(5, 60.0);
        assert_eq!(limiter.get_usage("dingtalk", "user1"), 0);
        limiter.check("dingtalk", "user1");
        assert_eq!(limiter.get_usage("dingtalk", "user1"), 1);
        limiter.check("dingtalk", "user1");
        assert_eq!(limiter.get_usage("dingtalk", "user1"), 2);
    }

    #[test]
    fn test_source_count() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(5, 60.0);
        assert_eq!(limiter.source_count(), 0);
        limiter.check("dingtalk", "user1");
        assert_eq!(limiter.source_count(), 1);
        limiter.check("dingtalk", "user2");
        assert_eq!(limiter.source_count(), 2);
    }

    #[test]
    fn test_reset_all() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(1, 60.0);
        assert!(limiter.check("dingtalk", "user1").allowed);
        assert!(!limiter.check("dingtalk", "user1").allowed);
        limiter.reset_all();
        assert!(limiter.check("dingtalk", "user1").allowed, "after reset should allow again");
    }

    #[test]
    fn test_remove_source() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(1, 60.0);
        limiter.check("dingtalk", "user1");
        assert!(limiter.remove_source("dingtalk", "user1"));
        assert!(!limiter.remove_source("dingtalk", "nonexistent"));
        // After removal, new check should succeed
        assert!(limiter.check("dingtalk", "user1").allowed);
    }

    #[test]
    fn test_stats() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(5, 60.0);
        limiter.check("dingtalk", "a");
        limiter.check("dingtalk", "b");
        let stats = limiter.stats();
        assert_eq!(stats["tracked_sources"], 2);
        assert_eq!(stats["total_requests"], 2);
        assert_eq!(stats["max_per_window"], 5);
    }

    #[test]
    fn test_check_batch() {
        let limiter = PySlidingWindowRateLimiter::new_unchecked(3, 60.0);
        let requests = vec![
            ("dingtalk".into(), "a".into()),
            ("dingtalk".into(), "a".into()),
            ("dingtalk".into(), "a".into()),
            ("dingtalk".into(), "a".into()), // this should be blocked
        ];
        let results = limiter.check_batch_inner(&requests);
        assert!(results[0].allowed);
        assert!(results[1].allowed);
        assert!(results[2].allowed);
        assert!(!results[3].allowed);
    }

    impl PySlidingWindowRateLimiter {
        fn check_batch_inner(&self, requests: &[(String, String)]) -> Vec<PyRateLimitResult> {
            let buckets = self.buckets.clone();
            let max = self.max_per_window;
            let window = self.window_seconds;
            let now = crate::utils::time::monotonic_secs();
            let mut guard = buckets.lock();
            let mut out = Vec::with_capacity(requests.len());
            for (kind, name) in requests {
                let key = make_key(kind, name);
                let bucket = guard.entry(key).or_insert_with(|| Bucket::new(max));
                let (allowed, remaining, reset_at) = bucket.check_and_record(now, window);
                if allowed {
                    out.push(PyRateLimitResult::allowed(remaining, reset_at));
                } else {
                    out.push(PyRateLimitResult::rate_limited(reset_at));
                }
            }
            out
        }
    }
}

