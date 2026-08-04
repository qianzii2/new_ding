//! 异步熔断器 — 基于 tokio 的状态机。
//!

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::Mutex as StdMutex;
use std::time::Instant;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3_async_runtimes::tokio::future_into_py;
use serde::{Deserialize, Serialize};
use tokio::sync::Mutex;

const DEFAULT_FAILURE_THRESHOLD: u32 = 5;
const DEFAULT_SUCCESS_THRESHOLD: u32 = 2;
const DEFAULT_RECOVERY_SECS: f64 = 30.0;
/// 熔断器名称最大长度，防止哈希碰撞攻击
const MAX_BREAKER_NAME_LENGTH: usize = 256;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
enum CircuitState {
    Closed,
    Open,
    HalfOpen,
}

impl CircuitState {
    #[inline]
    fn as_str(self) -> &'static str {
        match self {
            CircuitState::Closed => "CLOSED",
            CircuitState::Open => "OPEN",
            CircuitState::HalfOpen => "HALF_OPEN",
        }
    }
}

#[derive(Debug, Clone)]
struct Inner {
    state: CircuitState,
    failure_count: u32,
    success_count: u32,
    /// 自进入 HalfOpen 以来已通过的探测数；用来限制并发数。
    half_open_probes: u32,
    last_failure_instant: Option<Instant>,
}

impl Inner {
    fn new() -> Self {
        Self {
            state: CircuitState::Closed,
            failure_count: 0,
            success_count: 0,
            half_open_probes: 0,
            last_failure_instant: None,
        }
    }

    fn reset(&mut self) {
        self.state = CircuitState::Closed;
        self.failure_count = 0;
        self.success_count = 0;
        self.half_open_probes = 0;
        self.last_failure_instant = None;
    }
}

#[pyclass(module = "corecore", name = "CircuitState", skip_from_py_object)]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyCircuitState {
    #[pyo3(get)]
    pub state: String,
    #[pyo3(get)]
    pub failure_count: u32,
    #[pyo3(get)]
    pub success_count: u32,
    #[pyo3(get)]
    pub last_failure_elapsed: Option<f64>,
}

#[pyclass(module = "corecore", name = "CircuitBreaker", skip_from_py_object)]
#[derive(Clone)]
pub struct PyCircuitBreaker {
    name: String,
    failure_threshold: u32,
    success_threshold: u32,
    recovery_timeout_secs: f64,
    half_open_limit: u32,
    inner: Arc<Mutex<Inner>>,
}

impl PyCircuitBreaker {
    pub fn new(
        name: &str,
        failure_threshold: Option<u32>,
        success_threshold: Option<u32>,
        recovery_timeout_secs: Option<f64>,
        half_open_limit: Option<u32>,
    ) -> Self {
        Self {
            name: name.to_string(),
            failure_threshold: failure_threshold.unwrap_or(DEFAULT_FAILURE_THRESHOLD),
            success_threshold: success_threshold.unwrap_or(DEFAULT_SUCCESS_THRESHOLD),
            recovery_timeout_secs: recovery_timeout_secs.unwrap_or(DEFAULT_RECOVERY_SECS),
            half_open_limit: half_open_limit.unwrap_or(1),
            inner: Arc::new(Mutex::new(Inner::new())),
        }
    }
}

#[pymethods]
impl PyCircuitBreaker {
    #[new]
    #[pyo3(signature = (name, failure_threshold=None, success_threshold=None, recovery_timeout_secs=None, half_open_limit=None))]
    fn py_new(
        name: &str,
        failure_threshold: Option<u32>,
        success_threshold: Option<u32>,
        recovery_timeout_secs: Option<f64>,
        half_open_limit: Option<u32>,
    ) -> PyResult<Self> {
        // 名称长度限制，防止哈希碰撞攻击
        if name.is_empty() {
            return Err(PyValueError::new_err("name 不能为空"));
        }
        if name.len() > MAX_BREAKER_NAME_LENGTH {
            return Err(PyValueError::new_err(format!(
                "name 过长（>{}字符）",
                MAX_BREAKER_NAME_LENGTH
            )));
        }
        if let Some(t) = failure_threshold {
            if t == 0 {
                return Err(PyValueError::new_err("failure_threshold 必须 > 0"));
            }
        }
        if let Some(t) = success_threshold {
            if t == 0 {
                return Err(PyValueError::new_err("success_threshold 必须 > 0"));
            }
        }
        if let Some(secs) = recovery_timeout_secs {
            // 允许 0.0：等价于瞬时从 OPEN 切到 HALF_OPEN，便于测试与"立即恢复"语义。
            if !secs.is_finite() || secs < 0.0 {
                return Err(PyValueError::new_err(
                    "recovery_timeout_secs 必须是有限非负数",
                ));
            }
        }
        if let Some(l) = half_open_limit {
            if l == 0 {
                return Err(PyValueError::new_err("half_open_limit 必须 > 0"));
            }
        }
        Ok(Self::new(
            name,
            failure_threshold,
            success_threshold,
            recovery_timeout_secs,
            half_open_limit,
        ))
    }

    /// 异步方法：通过 pyo3-async-runtimes 转成 Python awaitable。
    fn can_proceed<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let inner = self.inner.clone();
        let recovery = self.recovery_timeout_secs;
        let half_open_limit = self.half_open_limit;
        future_into_py(py, async move {
            let mut guard = inner.lock().await;
            let result = match guard.state {
                CircuitState::Closed => (true, "CLOSED".to_string()),
                CircuitState::Open => {
                    let mut out = (false, "OPEN".to_string());
                    if let Some(t) = guard.last_failure_instant {
                        if t.elapsed().as_secs_f64() >= recovery {
                            // 进入 HALF_OPEN 时"自动通过"第一个探针，语义上等价于：
                            //   (1) half_open_probes 从 0 开始；
                            //   (2) 检查 >= half_open_limit（limit=1 时 0>=1 为 false）；
                            //   (3) 通过则 half_open_probes+=1（变为 1）。
                            // 因此 half_open_limit=1 保证了最多只有一个探针通过。
                            guard.state = CircuitState::HalfOpen;
                            guard.success_count = 0;
                            guard.half_open_probes = 0;
                            if guard.half_open_probes >= half_open_limit {
                                out = (false, "TOO_MANY_PROBES".to_string());
                            } else {
                                guard.half_open_probes += 1;
                                out = (true, "HALF_OPEN".to_string());
                            }
                        }
                    }
                    out
                }
                CircuitState::HalfOpen => {
                    if guard.half_open_probes >= half_open_limit {
                        (false, "TOO_MANY_PROBES".to_string())
                    } else {
                        guard.half_open_probes += 1;
                        (true, "HALF_OPEN".to_string())
                    }
                }
            };
            drop(guard);
            Ok(result)
        })
    }

    fn record_success<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let inner = self.inner.clone();
        let success_threshold = self.success_threshold;
        future_into_py(py, async move {
            let mut guard = inner.lock().await;
            match guard.state {
                CircuitState::HalfOpen => {
                    guard.success_count += 1;
                    if guard.success_count >= success_threshold {
                        guard.state = CircuitState::Closed;
                        guard.failure_count = 0;
                        guard.success_count = 0;
                        guard.half_open_probes = 0;
                    }
                }
                CircuitState::Closed => {
                    guard.failure_count = guard.failure_count.saturating_sub(1);
                }
                CircuitState::Open => {}
            }
            Ok(())
        })
    }

    fn record_failure<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let inner = self.inner.clone();
        let failure_threshold = self.failure_threshold;
        future_into_py(py, async move {
            let mut guard = inner.lock().await;
            guard.failure_count += 1;
            guard.last_failure_instant = Some(Instant::now());
            match guard.state {
                CircuitState::HalfOpen => {
                    // 探针失败 → 直接回 OPEN；清零探针数。
                    guard.state = CircuitState::Open;
                    guard.half_open_probes = 0;
                }
                CircuitState::Closed => {
                    if guard.failure_count >= failure_threshold {
                        guard.state = CircuitState::Open;
                    }
                }
                CircuitState::Open => {}
            }
            Ok(())
        })
    }

    fn get_state<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let inner = self.inner.clone();
        future_into_py(py, async move {
            let guard = inner.lock().await;
            let last = guard
                .last_failure_instant
                .map(|t| t.elapsed().as_secs_f64());
            let snapshot = PyCircuitState {
                state: guard.state.as_str().to_string(),
                failure_count: guard.failure_count,
                success_count: guard.success_count,
                last_failure_elapsed: last,
            };
            drop(guard);
            Ok(snapshot)
        })
    }

    fn reset<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        let inner = self.inner.clone();
        future_into_py(py, async move {
            let mut guard = inner.lock().await;
            guard.reset();
            Ok(())
        })
    }

    #[getter]
    fn name(&self) -> &str {
        &self.name
    }

    fn failure_threshold(&self) -> u32 {
        self.failure_threshold
    }

    fn success_threshold(&self) -> u32 {
        self.success_threshold
    }

    fn recovery_timeout_secs(&self) -> f64 {
        self.recovery_timeout_secs
    }
}

/// 注册表：按 name 存储熔断器实例。Inner 内部已经走 `Arc<Mutex<Inner>>`，
/// 克隆 `PyCircuitBreaker` 共享状态，因此注册表无需额外 `Arc`。
#[pyclass(module = "corecore", name = "CircuitBreakerRegistry")]
pub struct PyCircuitBreakerRegistry {
    breakers: Arc<StdMutex<HashMap<String, PyCircuitBreaker>>>,
    default_failure: u32,
    default_success: u32,
    default_recovery: f64,
    default_half_open_limit: u32,
}

impl PyCircuitBreakerRegistry {
    pub fn new(
        failure_threshold: Option<u32>,
        success_threshold: Option<u32>,
        recovery_timeout_secs: Option<f64>,
        half_open_limit: Option<u32>,
    ) -> Self {
        Self {
            breakers: Arc::new(StdMutex::new(HashMap::new())),
            default_failure: failure_threshold.unwrap_or(DEFAULT_FAILURE_THRESHOLD),
            default_success: success_threshold.unwrap_or(DEFAULT_SUCCESS_THRESHOLD),
            default_recovery: recovery_timeout_secs.unwrap_or(DEFAULT_RECOVERY_SECS),
            default_half_open_limit: half_open_limit.unwrap_or(1),
        }
    }
}

#[pymethods]
impl PyCircuitBreakerRegistry {
    #[new]
    #[pyo3(signature = (failure_threshold=None, success_threshold=None, recovery_timeout_secs=None, half_open_limit=None))]
    fn py_new(
        failure_threshold: Option<u32>,
        success_threshold: Option<u32>,
        recovery_timeout_secs: Option<f64>,
        half_open_limit: Option<u32>,
    ) -> Self {
        Self::new(
            failure_threshold,
            success_threshold,
            recovery_timeout_secs,
            half_open_limit,
        )
    }

    fn get_or_create(&self, name: &str) -> PyCircuitBreaker {
        let mut guard = self.breakers.lock().expect("registry mutex poisoned");
        if let Some(existing) = guard.get(name) {
            return existing.clone();
        }
        let breaker = PyCircuitBreaker::new(
            name,
            Some(self.default_failure),
            Some(self.default_success),
            Some(self.default_recovery),
            Some(self.default_half_open_limit),
        );
        guard.insert(name.to_string(), breaker.clone());
        breaker
    }

    fn remove(&self, name: &str) -> bool {
        self.breakers
            .lock()
            .expect("registry mutex poisoned")
            .remove(name)
            .is_some()
    }

    fn len(&self) -> usize {
        self.breakers.lock().expect("registry mutex poisoned").len()
    }

    fn is_empty(&self) -> bool {
        self.breakers
            .lock()
            .expect("registry mutex poisoned")
            .is_empty()
    }

    fn names(&self) -> Vec<String> {
        self.breakers
            .lock()
            .expect("registry mutex poisoned")
            .keys()
            .cloned()
            .collect()
    }

    fn clear(&self) {
        self.breakers
            .lock()
            .expect("registry mutex poisoned")
            .clear();
    }
}

#[pyclass(module = "corecore", name = "CircuitOpenError", skip_from_py_object)]
#[derive(Debug, Clone)]
pub struct PyCircuitOpenError {
    #[pyo3(get)]
    pub breaker_name: String,
    #[pyo3(get)]
    pub message: String,
}

#[pymethods]
impl PyCircuitOpenError {
    #[new]
    fn py_new(breaker_name: String, message: String) -> Self {
        Self {
            breaker_name,
            message,
        }
    }

    fn __str__(&self) -> String {
        format!("CircuitOpenError: {}", self.message)
    }

    fn __repr__(&self) -> String {
        format!("CircuitOpenError(breaker_name={}, message={})", self.breaker_name, self.message)
    }
}

#[pyfunction]
#[pyo3(signature = (name, failure_threshold=None, success_threshold=None, recovery_timeout_secs=None, half_open_limit=None))]
pub fn create_circuit_breaker(
    name: &str,
    failure_threshold: Option<u32>,
    success_threshold: Option<u32>,
    recovery_timeout_secs: Option<f64>,
    half_open_limit: Option<u32>,
) -> PyResult<PyCircuitBreaker> {
    PyCircuitBreaker::py_new(
        name,
        failure_threshold,
        success_threshold,
        recovery_timeout_secs,
        half_open_limit,
    )
}

#[pyfunction]
#[pyo3(signature = (failure_threshold=None, success_threshold=None, recovery_timeout_secs=None, half_open_limit=None))]
pub fn create_circuit_breaker_registry(
    failure_threshold: Option<u32>,
    success_threshold: Option<u32>,
    recovery_timeout_secs: Option<f64>,
    half_open_limit: Option<u32>,
) -> PyCircuitBreakerRegistry {
    PyCircuitBreakerRegistry::new(
        failure_threshold,
        success_threshold,
        recovery_timeout_secs,
        half_open_limit,
    )
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;

    /// 内部状态机纯函数版本：直接操作 `Arc<Mutex<Inner>>`，
    /// 不经过 pymethods；Python 端则通过 `pyo3-async-runtimes` 桥接。
    async fn can_proceed_inner(
        inner: &Arc<Mutex<Inner>>,
        recovery: f64,
        half_open_limit: u32,
    ) -> (bool, &'static str) {
        let mut guard = inner.lock().await;
        match guard.state {
            CircuitState::Closed => (true, "CLOSED"),
            CircuitState::Open => {
                if let Some(t) = guard.last_failure_instant {
                    if t.elapsed().as_secs_f64() >= recovery {
                        guard.state = CircuitState::HalfOpen;
                        guard.success_count = 0;
                        guard.half_open_probes = 0;
                        // 进入 HalfOpen 同样消耗一个探针，保持 pymethods 实现一致。
                        if guard.half_open_probes >= half_open_limit {
                            return (false, "TOO_MANY_PROBES");
                        }
                        guard.half_open_probes += 1;
                        return (true, "HALF_OPEN");
                    }
                }
                (false, "OPEN")
            }
            CircuitState::HalfOpen => {
                if guard.half_open_probes >= half_open_limit {
                    (false, "TOO_MANY_PROBES")
                } else {
                    guard.half_open_probes += 1;
                    (true, "HALF_OPEN")
                }
            }
        }
    }

    async fn record_failure_inner(inner: &Arc<Mutex<Inner>>, failure_threshold: u32) {
        let mut guard = inner.lock().await;
        guard.failure_count += 1;
        guard.last_failure_instant = Some(Instant::now());
        match guard.state {
            CircuitState::HalfOpen => {
                guard.state = CircuitState::Open;
                guard.half_open_probes = 0;
            }
            CircuitState::Closed => {
                if guard.failure_count >= failure_threshold {
                    guard.state = CircuitState::Open;
                }
            }
            CircuitState::Open => {}
        }
    }

    async fn record_success_inner(inner: &Arc<Mutex<Inner>>, success_threshold: u32) {
        let mut guard = inner.lock().await;
        match guard.state {
            CircuitState::HalfOpen => {
                guard.success_count += 1;
                if guard.success_count >= success_threshold {
                    guard.state = CircuitState::Closed;
                    guard.failure_count = 0;
                    guard.success_count = 0;
                    guard.half_open_probes = 0;
                }
            }
            CircuitState::Closed => {
                guard.failure_count = guard.failure_count.saturating_sub(1);
            }
            CircuitState::Open => {}
        }
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn opens_after_failures() {
        let cb = PyCircuitBreaker::new("t", Some(2), Some(1), Some(60.0), Some(1));
        let (allowed, state) =
            can_proceed_inner(&cb.inner, cb.recovery_timeout_secs, cb.half_open_limit).await;
        assert!(allowed);
        assert_eq!(state, "CLOSED");

        for _ in 0..2 {
            record_failure_inner(&cb.inner, cb.failure_threshold).await;
        }
        let (allowed, state) =
            can_proceed_inner(&cb.inner, cb.recovery_timeout_secs, cb.half_open_limit).await;
        assert!(!allowed);
        assert_eq!(state, "OPEN");
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn half_open_limit_caps_concurrent_probes() {
        let cb = PyCircuitBreaker::new("t", Some(1), Some(2), Some(0.0), Some(1));
        record_failure_inner(&cb.inner, cb.failure_threshold).await;
        // 第一次 can_proceed：立即进入 HALF_OPEN，并通过 1 个探针。
        let (allowed, state) =
            can_proceed_inner(&cb.inner, cb.recovery_timeout_secs, cb.half_open_limit).await;
        assert!(allowed, "首次探针应被放行");
        assert_eq!(state, "HALF_OPEN");
        // 第二次：half_open_probes 已达上限 1，应被拒绝。
        let (allowed, state) =
            can_proceed_inner(&cb.inner, cb.recovery_timeout_secs, cb.half_open_limit).await;
        assert!(!allowed, "达到 half_open_limit 后必须拒绝");
        assert_eq!(state, "TOO_MANY_PROBES");
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn recovers_after_success_in_half_open() {
        let cb = PyCircuitBreaker::new("t", Some(1), Some(1), Some(0.0), Some(8));
        record_failure_inner(&cb.inner, cb.failure_threshold).await;
        let _ = can_proceed_inner(&cb.inner, cb.recovery_timeout_secs, cb.half_open_limit).await;
        record_success_inner(&cb.inner, cb.success_threshold).await;
        let guard = cb.inner.lock().await;
        assert!(matches!(guard.state, CircuitState::Closed));
    }

    #[test]
    fn registry_reuses_instance() {
        let r = PyCircuitBreakerRegistry::new(Some(3), Some(1), Some(30.0), Some(1));
        let a = r.get_or_create("a");
        let b = r.get_or_create("a");
        // 状态共享（Arc 内层），通过 name 验证。
        assert_eq!(a.name, b.name);
        assert_eq!(
            a.inner.as_ref() as *const _ as usize,
            b.inner.as_ref() as *const _ as usize
        );
    }

    /// 名称长度限制测试：拒绝空名称
    #[test]
    fn reject_empty_name() {
        let result = PyCircuitBreaker::py_new("", None, None, None, None);
        assert!(result.is_err());
    }

    /// 名称长度限制测试：拒绝超长名称
    #[test]
    fn reject_overly_long_name() {
        let long_name = "a".repeat(257);
        let result = PyCircuitBreaker::py_new(&long_name, None, None, None, None);
        assert!(result.is_err());
    }

    /// 名称长度限制测试：允许正常长度名称
    #[test]
    fn allow_normal_name_length() {
        // 256 字符应该可以
        let normal_name = "a".repeat(256);
        let result = PyCircuitBreaker::py_new(&normal_name, None, None, None, None);
        assert!(result.is_ok());
    }
}
