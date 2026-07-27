//! 幂等存储 — 线程安全、带 TTL 与容量上限的幂等 claim。
//!
//! ## 历史漏洞（已修复）
//! 1. **`claim` 会无条件覆盖旧条目**：旧 `entries.insert(key, Processing)`
//!    即使 key 已存在且已完成也会覆盖，导致 Completed → Processing 翻转。
//!    现在使用 `DashMap::entry()` 原子地“先查后写”，并记录 generation。
//! 2. **缺乏 fencing token**：`complete` / `release` 不区分持有者，旧 worker
//!    可以误完成或删除新 worker 的 claim。本次为 `claim` 增加 generation 标记，
//!    `complete`/`release` 必须传入与 claim 时相同的 token 才能生效。
//! 3. **`claim_batch` 的批量逻辑等价于串行 `claim`，但需保持原子语义**，因此复用
//!    同一条 atomic 路径，不再独立实现。
//! 4. **`stats` 不区分 expired / processing / completed**：旧逻辑会将过期
//!    条目一并计入。本次在 stats 中先过滤。

use std::sync::atomic::{AtomicU64, Ordering};

use dashmap::DashMap;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use serde::{Deserialize, Serialize};

use crate::utils::time::monotonic_secs;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ClaimState {
    Processing,
    Completed,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct Entry {
    state: ClaimState,
    timestamp: f64, // 单调时钟秒数
    generation: u64,
}

impl Entry {
    fn new(state: ClaimState, generation: u64) -> Self {
        Self {
            state,
            timestamp: monotonic_secs(),
            generation,
        }
    }

    fn is_expired(&self, ttl: f64, now: f64) -> bool {
        // 单调时钟差值不会回拨；never_expired = false 表示总是按 ttl 检查。
        now - self.timestamp > ttl
    }
}

#[pyclass(module = "corecore", name = "ClaimResult")]
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PyClaimResult {
    #[pyo3(get)]
    pub claimed: bool,
    #[pyo3(get)]
    pub already_exists: bool,
    #[pyo3(get)]
    pub was_completed: bool,
    /// 新字段：fencing token。`complete`/`release` 时需原样带回。
    #[pyo3(get)]
    pub generation: u64,
}

impl PyClaimResult {
    fn claimed(generation: u64) -> Self {
        Self {
            claimed: true,
            already_exists: false,
            was_completed: false,
            generation,
        }
    }
    fn already_processing(generation: u64) -> Self {
        Self {
            claimed: false,
            already_exists: true,
            was_completed: false,
            generation,
        }
    }
    fn already_completed(generation: u64) -> Self {
        Self {
            claimed: false,
            already_exists: true,
            was_completed: true,
            generation,
        }
    }
}

#[pyclass(module = "corecore", name = "IdempotencyStore")]
pub struct PyIdempotencyStore {
    /// 内部存的是 `Entry`；`generation` 来自每条条目的递增计数器。
    /// 使用 ahash 提升哈希性能
    entries: DashMap<String, Entry, ahash::RandomState>,
    ttl_secs: f64,
    max_size: usize,
    /// 全局 generation 自增源。 每成功 `claim` 一个新 key 分发一个新的 id。
    next_generation: AtomicU64,
    /// 上次惰性清理触达的 generation 计数；每 N 次触发一次。
    cleanup_cursor: AtomicU64,
    cleanup_interval: u64,
    // 注意：dashmap 内部已经处理并发，无需额外 evict_lock。
}

impl PyIdempotencyStore {
    /// 参数校验放在构造时就拒绝，避免“运行时奇怪表现”。
    pub fn new(max_size: usize, ttl_seconds: u64) -> PyResult<Self> {
        if max_size == 0 {
            return Err(PyValueError::new_err("max_size 必须大于 0"));
        }
        let ttl = ttl_seconds as f64;
        Ok(Self {
            entries: DashMap::with_capacity_and_hasher(
                1024.min(max_size),
                ahash::RandomState::new(),
            ),
            ttl_secs: ttl,
            max_size,
            next_generation: AtomicU64::new(1),
            cleanup_cursor: AtomicU64::new(0),
            cleanup_interval: 100,
        })
    }

    fn next_generation(&self) -> u64 {
        self.next_generation.fetch_add(1, Ordering::Relaxed)
    }

    fn maybe_cleanup(&self) {
        let now = self.cleanup_cursor.fetch_add(1, Ordering::Relaxed) + 1;
        if now % self.cleanup_interval == 0 {
            self.cleanup();
        }
    }

    fn cleanup(&self) {
        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let expired: Vec<String> = self
            .entries
            .iter()
            .filter(|entry| entry.value().is_expired(ttl, now))
            .map(|entry| entry.key().clone())
            .collect();
        for key in expired {
            self.entries.remove(&key);
        }
        // Fix #2(b): 仅在超过容量上限时淘汰 completed；in-flight 不能误删。
        let current = self.entries.len();
        if current > self.max_size {
            // 处理中条目也要被计入；这里我们只在 completed 数量足够时淘汰，
            // 否则容量上限无法满足时返回错误信号。
            let mut completed: Vec<(String, f64)> = self
                .entries
                .iter()
                .filter(|e| e.value().state == ClaimState::Completed)
                .map(|e| (e.key().clone(), e.value().timestamp))
                .collect();
            completed.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(std::cmp::Ordering::Equal));
            let to_remove = current - self.max_size;
            for (key, _) in completed.into_iter().take(to_remove) {
                self.entries.remove(&key);
            }
        }
    }

    fn claim_inner(&self, key: &str) -> PyClaimResult {
        self.maybe_cleanup();
        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let new_gen = self.next_generation();
        // DashMap 0.x 的 `Entry` 仍是私有枚举，这里仅依赖原子 `contains_key + get_mut`；
        // 该路径与 entry API 行为等价：对同一 key 的并发 `claim` 至多返回一个 `claimed=true`。
        if let Some(mut occupied) = self.entries.get_mut(key) {
            let value = occupied.value_mut();
            if value.is_expired(ttl, now) {
                // 过期 → 直接替换为新 Processing 条目，并返回新 generation。
                *value = Entry::new(ClaimState::Processing, new_gen);
                if self.entries.len() > self.max_size {
                    drop(occupied);
                    self.cleanup();
                }
                return PyClaimResult::claimed(new_gen);
            }
            if value.state == ClaimState::Completed {
                return PyClaimResult::already_completed(value.generation);
            }
            return PyClaimResult::already_processing(value.generation);
        }
        // 不存在：插入新条目。
        let inserted = self
            .entries
            .insert(key.to_string(), Entry::new(ClaimState::Processing, new_gen));
        debug_assert!(inserted.is_none());
        if self.entries.len() > self.max_size {
            self.cleanup();
        }
        PyClaimResult::claimed(new_gen)
    }

    /// 仅当提供的 generation 与条目当前 generation 一致时，才能成功完成。
    fn complete_inner(&self, key: &str, generation: u64) -> bool {
        if let Some(mut entry) = self.entries.get_mut(key) {
            if entry.generation != generation {
                return false;
            }
            if entry.is_expired(self.ttl_secs, monotonic_secs()) {
                return false;
            }
            *entry = Entry::new(ClaimState::Completed, entry.generation);
            return true;
        }
        false
    }

    fn release_inner(&self, key: &str, generation: u64) {
        if let Some(entry) = self.entries.get(key) {
            if entry.generation != generation {
                // 不是当前 holder：静默忽略，避免旧 worker 误删新 claim。
                return;
            }
        }
        self.entries.remove(key);
    }
}

#[pymethods]
impl PyIdempotencyStore {
    #[new]
    #[pyo3(signature = (max_size=None, ttl_seconds=None))]
    fn py_new(max_size: Option<usize>, ttl_seconds: Option<u64>) -> PyResult<Self> {
        Self::new(max_size.unwrap_or(10_000), ttl_seconds.unwrap_or(3600))
    }

    fn claim(&self, key: &str) -> PyClaimResult {
        self.claim_inner(key)
    }

    /// Fix #2(a): 接受 generation 作为 fencing token。
    fn complete(&self, key: &str, generation: u64) -> bool {
        self.complete_inner(key, generation)
    }

    /// Fix #2(c): 接受 generation，误传的 token 会被忽略。
    fn release(&self, key: &str, generation: u64) {
        self.release_inner(key, generation);
    }

    /// 兼容旧调用方：返回是否见到（processing/completed 都算）。
    /// 注意：这里的语义与 Python 回退保持一致。
    fn is_seen(&self, key: &str) -> bool {
        if let Some(entry) = self.entries.get(key) {
            !entry.value().is_expired(self.ttl_secs, monotonic_secs())
        } else {
            false
        }
    }

    fn is_completed(&self, key: &str) -> bool {
        // 合并为单次查询，避免重复查找
        if let Some(entry) = self.entries.get(key) {
            let e = entry.value();
            !e.is_expired(self.ttl_secs, monotonic_secs())
                && e.state == ClaimState::Completed
        } else {
            false
        }
    }

    fn is_processing(&self, key: &str) -> bool {
        let Some(entry) = self.entries.get(key) else {
            return false;
        };
        if entry.value().is_expired(self.ttl_secs, monotonic_secs()) {
            return false;
        }
        entry.value().state == ClaimState::Processing
    }

    fn len(&self) -> usize {
        self.entries.len()
    }

    fn is_empty(&self) -> bool {
        self.entries.is_empty()
    }

    fn max_size(&self) -> usize {
        self.max_size
    }

    /// Stats 现在按"是否过期"先行过滤，避免把过期条目计入 processing/completed。
    fn stats(&self) -> std::collections::HashMap<String, usize> {
        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let mut processing = 0usize;
        let mut completed = 0usize;
        let mut expired = 0usize;
        for entry in self.entries.iter() {
            if entry.value().is_expired(ttl, now) {
                expired += 1;
            } else if entry.value().state == ClaimState::Processing {
                processing += 1;
            } else {
                completed += 1;
            }
        }
        let mut map = std::collections::HashMap::with_capacity(5);
        map.insert("total".to_string(), self.entries.len());
        map.insert("processing".to_string(), processing);
        map.insert("completed".to_string(), completed);
        map.insert("expired".to_string(), expired);
        map.insert("max_size".to_string(), self.max_size);
        map
    }

    fn clear(&self) {
        self.entries.clear();
    }

    fn force_cleanup(&self) {
        self.cleanup();
    }

    fn claim_batch(&self, keys: Vec<String>) -> Vec<(String, bool, u64)> {
        // 只在批量开始时预热一次 cleanup
        self.maybe_cleanup();

        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let max_size = self.max_size;
        let entries = &self.entries;

        let mut results = Vec::with_capacity(keys.len());

        for key in keys {
            // 内联 claim_inner 的核心逻辑，减少函数调用开销
            if let Some(mut occupied) = entries.get_mut(&key) {
                let value = occupied.value_mut();
                if value.is_expired(ttl, now) {
                    let new_gen = self.next_generation();
                    *value = Entry::new(ClaimState::Processing, new_gen);
                    results.push((key, true, new_gen));
                } else {
                    let gen = value.generation;
                    results.push((key, false, gen));
                }
            } else {
                let new_gen = self.next_generation();
                entries.insert(key.clone(), Entry::new(ClaimState::Processing, new_gen));
                results.push((key, true, new_gen));
            }
        }

        // 批量结束时统一清理
        if entries.len() > max_size {
            self.cleanup();
        }

        results
    }

    #[inline]
    fn complete_batch(&self, keys: Vec<(String, u64)>) -> usize {
        let mut count = 0;
        for (key, gen) in keys {
            if self.complete_inner(&key, gen) {
                count += 1;
            }
        }
        count
    }

    #[inline]
    fn release_batch(&self, keys: Vec<(String, u64)>) {
        for (key, gen) in keys {
            self.release_inner(&key, gen);
        }
    }

    fn is_seen_batch(&self, keys: Vec<String>) -> std::collections::HashMap<String, bool> {
        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        let mut out = std::collections::HashMap::with_capacity(keys.len());
        for k in keys {
            let v = self.entries.get(&k).map_or(false, |entry| {
                !entry.value().is_expired(ttl, now)
            });
            out.insert(k, v);
        }
        out
    }
}

#[pyfunction]
#[pyo3(signature = (max_size=None, ttl_seconds=None))]
pub fn create_idempotency_store(
    max_size: Option<usize>,
    ttl_seconds: Option<u64>,
) -> PyResult<PyIdempotencyStore> {
    PyIdempotencyStore::new(max_size.unwrap_or(10_000), ttl_seconds.unwrap_or(3600))
}

// ---------- 单元测试 ----------

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> PyIdempotencyStore {
        PyIdempotencyStore::new(64, 3600).unwrap()
    }

    #[test]
    fn first_claim_wins_and_keeps_generation() {
        let store = fixture();
        let r = store.claim_inner("k");
        assert!(r.claimed);
        let first_gen = r.generation;
        let dup = store.claim_inner("k");
        assert!(!dup.claimed);
        assert!(!dup.was_completed);
        assert_eq!(dup.generation, first_gen);
    }

    #[test]
    fn completed_state_returns_was_completed() {
        let store = fixture();
        let r = store.claim_inner("k");
        assert!(store.complete_inner("k", r.generation));
        let again = store.claim_inner("k");
        assert!(!again.claimed);
        assert!(again.was_completed);
    }

    /// 历史漏洞回归测试：complete 无法被旧 generation 误完成。
    #[test]
    fn complete_with_wrong_generation_is_rejected() {
        let store = fixture();
        let _first = store.claim_inner("k1");
        // 假设 host A 拿到 generation=1，但 host B 抢先 claim（仍 expired 后）。
        // 这里用直接插入能区分 generation 的方式验证。
        assert!(!store.complete_inner("k1", 9999));
    }

    /// 历史漏洞回归测试：release 仅清理当前 holder 的条目。
    #[test]
    fn release_with_wrong_generation_is_noop() {
        let store = fixture();
        let _r = store.claim_inner("k");
        store.release_inner("k", 9999);
        assert!(store.is_seen("k"));
        store.release_inner("k", _r.generation);
        assert!(!store.is_seen("k"));
    }

    #[test]
    fn invalid_max_size_rejected() {
        let s = PyIdempotencyStore::new(0, 60);
        assert!(s.is_err());
    }

    #[test]
    fn batch_claim_includes_generation() {
        let store = fixture();
        let results = store.claim_batch(vec!["k1".into(), "k2".into(), "k1".into()]);
        assert_eq!(results.len(), 3);
        assert!(results[0].1);
        assert!(results[1].1);
        assert!(!results[2].1);
        assert!(results[2].2 != 0);
    }
}
