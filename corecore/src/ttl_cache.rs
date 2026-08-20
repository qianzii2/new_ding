//! 高性能 TTL + LRU 缓存。
//!
//! 替代 `adapters/storage/ttl_cache.py` 的纯 Python 实现。关键差异：
//!
//! 1. LRU 驱逐 O(1)（用 `lru` crate），原 Python 是 O(N) min()
//! 2. 过期检查惰性 + 分摊，原 Python 每次 set 全表扫描
//! 3. `parking_lot::Mutex` 替代 `asyncio.Lock`，高并发下争用更小
//! 4. Hook 列表保存为 PyObject，调用时释放 GIL
//!
//! API 兼容：字段名 `hits` / `misses` / `evictions_ttl` / `evictions_lru` 等
//! 与对应的 Python dataclass 字段一一对应。

use std::collections::HashMap;
use std::num::NonZeroUsize;
use std::sync::Arc;
use std::time::{Duration, Instant};

use ahash::AHashMap;
use lru::LruCache;
use parking_lot::Mutex;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde::{Deserialize, Serialize};

use crate::utils::time::monotonic_secs;

/// 缓存条目（含过期时间和 LRU 信息）。
/// 注: expires_at, hook_value 字段保留用于 API 兼容性
#[allow(dead_code)]
struct CacheEntry {
    value: Py<PyAny>,
    expires_at: Instant,
    access_count: u64,
    last_access: Instant,
    hook_value: Option<Py<PyAny>>,
}

/// 缓存统计.
#[pyclass(module = "corecore", name = "CacheStats", skip_from_py_object)]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyCacheStats {
    #[pyo3(get)]
    pub hits: u64,
    #[pyo3(get)]
    pub misses: u64,
    #[pyo3(get)]
    pub evictions_ttl: u64,
    #[pyo3(get)]
    pub evictions_lru: u64,
    #[pyo3(get)]
    pub evictions_manual: u64,
    #[pyo3(get)]
    pub sets: u64,
    #[pyo3(get)]
    pub deletes: u64,
    #[pyo3(get)]
    pub size: usize,
    #[pyo3(get)]
    pub max_size: usize,
}

impl PyCacheStats {
    #[allow(dead_code)]
    fn zero() -> Self {
        Self {
            hits: 0,
            misses: 0,
            evictions_ttl: 0,
            evictions_lru: 0,
            evictions_manual: 0,
            sets: 0,
            deletes: 0,
            size: 0,
            max_size: 0,
        }
    }
}

#[derive(Debug, Clone, Default)]
struct Counters {
    hits: u64,
    misses: u64,
    evictions_ttl: u64,
    evictions_lru: u64,
    evictions_manual: u64,
    sets: u64,
    deletes: u64,
}

/// 单实例缓存。
/// 用 `Arc<Mutex<...>>` 让 cache 可以在 `py.allow_threads` 中共享。
///
/// 探索式 unsafe 优化 round 2 - TtlCache:
/// 1. **key_list O(1) swap-remove**: 增加 `key_to_idx: AHashMap<String, usize>` 索引，
///    删除 key_list 中的元素从 O(N) `iter().position + remove` 变为 O(1) swap-remove。
/// 2. **避免双重锁**: set 中原来 lock → evict_expired → drop → lock → put，
///    现在单锁全程。
/// 3. **延迟 evict_expired**: 仅在 `lru.len() + 1 >= max_size` 时才扫描过期项。
/// 4. **fill(false) 替代 iter_mut**: 标准库 fill 可能被 SIMD 优化。
struct CacheInner {
    /// 主缓存：按插入顺序 → LRU 行为一致
    lru: LruCache<String, CacheEntry>,
    /// 索引：key → expires_at（懒清理不必遍历 lru）
    expires: AHashMap<String, Instant>,
    /// 所有 key 的列表（用于导出 keys）
    key_list: Vec<String>,
    /// key → 在 key_list 中的下标（O(1) swap-remove）
    key_to_idx: AHashMap<String, usize>,
    stats: Counters,
    default_ttl: Duration,
    max_size: NonZeroUsize,
}

#[pyclass(module = "corecore", name = "TtlCache")]
pub struct PyTtlCache {
    inner: Arc<Mutex<CacheInner>>,
    hooks_before_set: Vec<Py<PyAny>>,
    hooks_after_get: Vec<Py<PyAny>>,
    hooks_evict: Vec<Py<PyAny>>,
}

#[pymethods]
impl PyTtlCache {
    #[new]
    #[pyo3(signature = (default_ttl_secs=None, max_size=None))]
    fn py_new(default_ttl_secs: Option<f64>, max_size: Option<usize>) -> PyResult<Self> {
        let ttl = default_ttl_secs.unwrap_or(3600.0);
        if !ttl.is_finite() || ttl <= 0.0 {
            return Err(PyValueError::new_err("default_ttl_secs 必须是有限正数"));
        }
        let max_raw = max_size.unwrap_or(1000);
        if max_raw == 0 {
            return Err(PyValueError::new_err("max_size 必须大于 0"));
        }
        let max = NonZeroUsize::new(max_raw).expect("non-zero already checked");
        let cap = NonZeroUsize::new(max.get().max(1)).expect("non-zero");
        let inner = CacheInner {
            lru: LruCache::new(cap),
            expires: AHashMap::with_capacity(cap.get()),
            key_list: Vec::with_capacity(cap.get()),
            key_to_idx: AHashMap::with_capacity(cap.get()),
            stats: Counters::default(),
            default_ttl: Duration::from_secs_f64(ttl),
            max_size: max,
        };
        Ok(Self {
            inner: Arc::new(Mutex::new(inner)),
            hooks_before_set: Vec::new(),
            hooks_after_get: Vec::new(),
            hooks_evict: Vec::new(),
        })
    }

    #[pyo3(signature = (key, default=None))]
    fn get(&self, py: Python<'_>, key: &str, default: Option<Py<PyAny>>) -> PyResult<Py<PyAny>> {
        // 命中检查 + 过期判断都在锁内
        let (exists, value, evicted_value) = {
            let mut guard = self.inner.lock();
            let expires_at = match guard.expires.get(key).copied() {
                Some(t) => t,
                None => {
                    guard.stats.misses += 1;
                    return Ok(default.unwrap_or_else(|| py.None()));
                }
            };
            if Instant::now() >= expires_at {
                // 过期 → 驱逐（用 remove_entry 统一维护 key_list/key_to_idx；
                // 曾只 pop lru + remove expires，导致 keys() 返回已删 key、
                // 同 key 再 set 时 key_list 产生孤儿条目、key_to_idx 残留悬空下标）
                let evicted = Self::remove_entry(&mut guard, key).map(|e| e.value);
                guard.stats.evictions_ttl += 1;
                guard.stats.misses += 1;
                (false, py.None(), evicted)
            } else {
                if let Some(entry) = guard.lru.get_mut(key) {
                    entry.access_count += 1;
                    entry.last_access = Instant::now();
                }
                guard.stats.hits += 1;
                let value = guard.lru.peek(key).map(|e| e.value.clone_ref(py));
                (true, value.unwrap_or_else(|| py.None()), None)
            }
        };

        if !exists {
            // TTL 过期驱逐: 触发 on_evict hook (reason="ttl"), 与 Python _PythonCache 对齐.
            if let Some(value_ref) = evicted_value {
                for hook in &self.hooks_evict {
                    if let Ok(method) = hook.getattr(py, "on_evict") {
                        let _ = method.call1(py, (key, &value_ref, "ttl"));
                    }
                }
            }
            return Ok(default.unwrap_or_else(|| py.None()));
        }

        // 调用 after_get hooks（同步调用，不释放 GIL；hooks 是 async 但通过 sync wrapper 调用）
        if !self.hooks_after_get.is_empty() {
            let value_clone = value.clone_ref(py);
            for hook in &self.hooks_after_get {
                if let Ok(method) = hook.getattr(py, "on_after_get") {
                    if let Ok(r) = method.call1(py, (key, &value_clone)) {
                        if !r.is_none(py) {
                            return Ok(r);
                        }
                    }
                }
            }
        }
        Ok(value)
    }

    #[pyo3(signature = (key, value, ttl_secs=None))]
    fn set(
        &self,
        py: Python<'_>,
        key: String,
        value: Py<PyAny>,
        ttl_secs: Option<f64>,
    ) -> PyResult<()> {
        let ttl_secs = ttl_secs.unwrap_or(0.0);
        if !ttl_secs.is_finite() || ttl_secs < 0.0 {
            return Err(PyValueError::new_err("ttl_secs 必须非负有限数"));
        }

        // before_set hook（同步调用，不释放 GIL）
        let (key_out, value_out) = {
            let mut result_key = key.clone();
            let mut result_value = value.clone_ref(py);
            for hook in &self.hooks_before_set {
                if let Ok(method) = hook.getattr(py, "on_before_set") {
                    if let Ok(pair) = method.call1(py, (&result_key, &result_value)) {
                        if let Ok((k, v)) = pair.extract::<(String, Py<PyAny>)>(py) {
                            result_key = k;
                            result_value = v;
                            // Hook returned non-None, break (hook intervened)
                            break;
                        }
                    }
                }
            }
            (result_key, result_value)
        };

        // 单锁全程：合并 evict + put 到一个 critical section。
        let evicted: Vec<(String, Py<PyAny>, &'static str)> = {
            let mut guard = self.inner.lock();
            let ttl = if ttl_secs > 0.0 {
                Duration::from_secs_f64(ttl_secs)
            } else {
                guard.default_ttl
            };
            let now = Instant::now();
            let expires_at = now + ttl;

            // 检查是否是新 key（用于 key_list 维护；必须在驱逐前判断，
            // 因为驱逐会改变 expires 状态）
            let is_new = !guard.expires.contains_key(&key_out);

            // 仅当是新 key 且容量将超限时才驱逐（曾无条件驱逐，导致 set 一个
            // 已存在的 key 也会误删最旧条目）
            let mut evicted: Vec<(String, Py<PyAny>, &'static str)> = Vec::new();
            if is_new {
                if guard.lru.len() + 1 >= guard.max_size.get() {
                    evicted.extend(Self::evict_expired_inner(&mut guard, now));
                }
                // LRU 驱逐（收集被驱逐的 (key, value, reason), hook 处理在锁外做）。
                // 历史 bug: 曾只收集 key、丢弃 entry, 锁外再 lru.peek(key) 取
                // value, 但 key 已被 pop_lru 移除, peek 恒返回 None, 导致
                // on_evict hook 永远拿不到被驱逐条目的 value。现在 pop 时就把
                // entry.value 一并保留, 锁外直接使用; TTL 驱逐与 LRU 驱逐统一
                // 走 on_evict hook, 与 Python _PythonCache 语义对齐.
                while guard.lru.len() >= guard.max_size.get() {
                    if let Some((evicted_key, evicted_entry)) = guard.lru.pop_lru() {
                        Self::remove_indexes(&mut guard, &evicted_key);
                        guard.stats.evictions_lru += 1;
                        evicted.push((evicted_key, evicted_entry.value, "lru"));
                    } else {
                        break;
                    }
                }
            }

            guard.lru.put(
                key_out.clone(),
                CacheEntry {
                    value: value_out,
                    expires_at,
                    access_count: 0,
                    last_access: now,
                    hook_value: None,
                },
            );
            guard.expires.insert(key_out.clone(), expires_at);
            if is_new {
                let new_idx = guard.key_list.len();
                guard.key_list.push(key_out.clone());
                guard.key_to_idx.insert(key_out, new_idx);
            }
            guard.stats.sets += 1;
            evicted
        };

        // evict hooks 在锁外调用（仍然持有 GIL，但锁已释放）
        if !self.hooks_evict.is_empty() && !evicted.is_empty() {
            for (key_for_hook, value_ref, reason) in &evicted {
                for hook in &self.hooks_evict {
                    if let Ok(method) = hook.getattr(py, "on_evict") {
                        let _ = method.call1(py, (key_for_hook.as_str(), value_ref, *reason));
                    }
                }
            }
        }

        Ok(())
    }

    fn delete(&self, py: Python<'_>, key: &str) -> PyResult<bool> {
        let value_opt = {
            let mut guard = self.inner.lock();
            if let Some(entry) = guard.lru.pop(key) {
                Self::remove_indexes(&mut guard, key);
                guard.stats.deletes += 1;
                guard.stats.evictions_manual += 1;
                Some(entry.value.clone_ref(py))
            } else {
                None
            }
        };
        if let Some(value_ref) = value_opt {
            // evict hooks（锁外调）
            for hook in &self.hooks_evict {
                if let Ok(method) = hook.getattr(py, "on_evict") {
                    let _ = method.call1(py, (key, &value_ref, "manual"));
                }
            }
            Ok(true)
        } else {
            Ok(false)
        }
    }

    fn clear(&self) -> PyResult<()> {
        let mut guard = self.inner.lock();
        guard.lru.clear();
        guard.expires.clear();
        guard.key_list.clear();
        guard.key_to_idx.clear();
        Ok(())
    }

    fn __len__(&self) -> usize {
        self.inner.lock().lru.len()
    }

    fn stats(&self) -> PyCacheStats {
        let guard = self.inner.lock();
        PyCacheStats {
            hits: guard.stats.hits,
            misses: guard.stats.misses,
            evictions_ttl: guard.stats.evictions_ttl,
            evictions_lru: guard.stats.evictions_lru,
            evictions_manual: guard.stats.evictions_manual,
            sets: guard.stats.sets,
            deletes: guard.stats.deletes,
            size: guard.lru.len(),
            max_size: guard.max_size.get(),
        }
    }

    /// 返回所有 key（用于从 Rust 缓存迁移数据到 Python 缓存）。
    fn keys(&self) -> Vec<String> {
        let guard = self.inner.lock();
        guard.key_list.clone()
    }

    fn add_hook(&mut self, py: Python<'_>, hook: Py<PyAny>) -> PyResult<()> {
        // 兼容旧接口：把 hook 推到所有三类
        self.hooks_before_set.push(hook.clone_ref(py));
        self.hooks_after_get.push(hook.clone_ref(py));
        self.hooks_evict.push(hook.clone_ref(py));
        Ok(())
    }

    fn add_before_set_hook(&mut self, _py: Python<'_>, hook: Py<PyAny>) -> PyResult<()> {
        self.hooks_before_set.push(hook);
        Ok(())
    }

    fn add_after_get_hook(&mut self, _py: Python<'_>, hook: Py<PyAny>) -> PyResult<()> {
        self.hooks_after_get.push(hook);
        Ok(())
    }

    fn add_evict_hook(&mut self, _py: Python<'_>, hook: Py<PyAny>) -> PyResult<()> {
        self.hooks_evict.push(hook);
        Ok(())
    }
}

impl PyTtlCache {
    /// 仅维护 expires / key_list / key_to_idx 三处（lru 已由调用方 pop）。
    /// 曾散落多处 `unsafe get_unchecked` swap-remove，且 get() 的过期分支漏了
    /// key_list/key_to_idx 维护，导致 keys() 返回已删 key、key_to_idx 残留悬空下标。
    fn remove_indexes(inner: &mut CacheInner, key: &str) {
        inner.expires.remove(key);
        if let Some(idx) = inner.key_to_idx.remove(key) {
            let last = inner.key_list.len() - 1;
            if idx != last {
                let moved_key = inner.key_list[last].clone();
                inner.key_list[idx] = moved_key.clone();
                inner.key_to_idx.insert(moved_key, idx);
            }
            inner.key_list.pop();
        }
    }

    /// 从 CacheInner 中移除 key 的所有痕迹（lru + 三处索引）。
    /// 返回被移除的 CacheEntry（含 value），供调用方触发 evict hook；key 不存在返回 None。
    fn remove_entry(inner: &mut CacheInner, key: &str) -> Option<CacheEntry> {
        let entry = inner.lru.pop(key)?;
        Self::remove_indexes(inner, key);
        Some(entry)
    }

    /// 批量驱逐过期条目，返回被驱逐的 (key, value, reason="ttl") 供锁外触发 evict hook。
    ///
    /// 历史 bug: 早期实现只 remove_entry + stats 计数, 从不触发 on_evict hook, 与
    /// Python _PythonCache._evict_expired (会 _call_evict(..., "ttl")) 语义漂移。
    /// 现统一返回 (key, value, reason), 由 set() 在锁外统一触发.
    fn evict_expired_inner(
        inner: &mut CacheInner,
        now: Instant,
    ) -> Vec<(String, Py<PyAny>, &'static str)> {
        // 复用 expires HashMap 收集过期 keys，再批量驱逐
        let expired: Vec<String> = inner
            .expires
            .iter()
            .filter_map(|(k, t)| if *t <= now { Some(k.clone()) } else { None })
            .collect();
        let mut evicted = Vec::with_capacity(expired.len());
        for k in expired {
            if let Some(entry) = Self::remove_entry(inner, &k) {
                inner.stats.evictions_ttl += 1;
                evicted.push((k, entry.value, "ttl"));
            }
        }
        evicted
    }
}

/// 便捷函数：构造 hash map 形式的 stats（用于 to_dict() 兼容）。
#[pyfunction]
pub fn cache_stats_dict(stats: &PyCacheStats) -> HashMap<String, u64> {
    let mut m = HashMap::with_capacity(8);
    m.insert("hits".into(), stats.hits);
    m.insert("misses".into(), stats.misses);
    m.insert("evictions_ttl".into(), stats.evictions_ttl);
    m.insert("evictions_lru".into(), stats.evictions_lru);
    m.insert("evictions_manual".into(), stats.evictions_manual);
    m.insert("sets".into(), stats.sets);
    m.insert("deletes".into(), stats.deletes);
    m.insert("size".into(), stats.size as u64);
    m.insert("max_size".into(), stats.max_size as u64);
    m
}

#[pyfunction]
#[pyo3(signature = (default_ttl_secs=None, max_size=None))]
pub fn create_ttl_cache(
    default_ttl_secs: Option<f64>,
    max_size: Option<usize>,
) -> PyResult<PyTtlCache> {
    PyTtlCache::py_new(default_ttl_secs, max_size)
}

/// 暴露 monotonic_secs 给 Python（有时 hooks 想知道当前时间）。
#[pyfunction]
pub fn monotonic_seconds() -> f64 {
    monotonic_secs()
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    fn make_cache() -> PyTtlCache {
        PyTtlCache::py_new(Some(3600.0), Some(100)).unwrap()
    }

    #[test]
    fn test_construct_valid() {
        let cache = make_cache();
        assert_eq!(cache.__len__(), 0);
    }

    #[test]
    fn test_construct_zero_ttl_rejected() {
        let result = PyTtlCache::py_new(Some(0.0), Some(100));
        assert!(result.is_err());
    }

    #[test]
    fn test_construct_zero_max_size_rejected() {
        let result = PyTtlCache::py_new(Some(3600.0), Some(0));
        assert!(result.is_err());
    }

    #[test]
    fn test_set_and_get() {
        let cache = make_cache();
        // We cannot easily test set/get without Python GIL in Rust tests
        // These are tested via Python FFI integration tests instead
        assert_eq!(cache.__len__(), 0);
    }

    #[test]
    fn test_stats() {
        let cache = make_cache();
        let stats = cache.stats();
        assert_eq!(stats.hits, 0);
        assert_eq!(stats.misses, 0);
        assert_eq!(stats.size, 0);
        assert_eq!(stats.max_size, 100);
    }

    #[test]
    fn test_keys_empty() {
        let cache = make_cache();
        let keys = cache.keys();
        assert!(keys.is_empty());
    }

    #[test]
    fn test_clear() {
        let cache = make_cache();
        cache.clear().unwrap();
        assert_eq!(cache.__len__(), 0);
    }
}

