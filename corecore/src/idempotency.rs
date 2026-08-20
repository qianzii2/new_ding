//! 幂等存储 -- 线程安全、带 TTL 与容量上限的幂等 claim。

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

#[pyclass(module = "corecore", name = "ClaimResult", skip_from_py_object)]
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

        // 第一遍: 删除过期条目
        let expired_keys: Vec<String> = self
            .entries
            .iter()
            .filter(|e| e.value().is_expired(ttl, now))
            .map(|e| e.key().clone())
            .collect();
        for key in expired_keys {
            self.entries.remove(&key);
        }

        // 第二遍: 容量超限时淘汰最老的 completed 条目
        if self.entries.len() > self.max_size {
            let mut completed: Vec<(f64, String)> = self
                .entries
                .iter()
                .filter(|e| e.value().state == ClaimState::Completed)
                .map(|e| (e.value().timestamp, e.key().clone()))
                .collect();
            completed.sort_unstable_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
            let to_remove = self.entries.len() - self.max_size;
            for (_, key) in completed.into_iter().take(to_remove) {
                self.entries.remove(&key);
            }
        }
    }

    fn claim_inner(&self, key: &str) -> PyClaimResult {
        self.maybe_cleanup();
        let now = monotonic_secs();
        let ttl = self.ttl_secs;
        // 用 DashMap 的 entry API 原子完成"存在则改 / 不存在则插"，消除原先
        // get_mut 判空 + insert 两步之间的 TOCTOU 竞态（曾使两个并发线程对同一
        // 不存在的 key 都拿到 claimed=true，幂等被破坏）。entry 持有 shard 锁直到
        // match 结束，因此不能在 match 内调用 self.cleanup()（会再次加锁），统一放到下方。
        // next_generation 仅在真正需要新条目时调用 (避免 already_* 分支空耗 generation)。
        let result = match self.entries.entry(key.to_string()) {
            dashmap::mapref::entry::Entry::Occupied(mut occupied) => {
                let value = occupied.get_mut();
                if value.is_expired(ttl, now) {
                    // 过期 → 替换为新 Processing 条目。
                    let new_gen = self.next_generation();
                    *value = Entry::new(ClaimState::Processing, new_gen);
                    PyClaimResult::claimed(new_gen)
                } else if value.state == ClaimState::Completed {
                    PyClaimResult::already_completed(value.generation)
                } else {
                    PyClaimResult::already_processing(value.generation)
                }
            }
            dashmap::mapref::entry::Entry::Vacant(vacant) => {
                let new_gen = self.next_generation();
                vacant.insert(Entry::new(ClaimState::Processing, new_gen));
                PyClaimResult::claimed(new_gen)
            }
        };
        if self.entries.len() > self.max_size {
            self.cleanup();
        }
        result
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

    /// 接受 generation 作为 fencing token。
    fn complete(&self, key: &str, generation: u64) -> bool {
        self.complete_inner(key, generation)
    }

    /// 接受 generation，误传的 token 会被忽略。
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
            // 用 entry API 原子完成，消除与 claim_inner 相同的 get_mut+insert TOCTOU 竞态。
            match entries.entry(key.clone()) {
                dashmap::mapref::entry::Entry::Occupied(mut occupied) => {
                    let value = occupied.get_mut();
                    if value.is_expired(ttl, now) {
                        let new_gen = self.next_generation();
                        *value = Entry::new(ClaimState::Processing, new_gen);
                        results.push((key, true, new_gen));
                    } else {
                        let gen = value.generation;
                        results.push((key, false, gen));
                    }
                }
                dashmap::mapref::entry::Entry::Vacant(vacant) => {
                    let new_gen = self.next_generation();
                    vacant.insert(Entry::new(ClaimState::Processing, new_gen));
                    results.push((key, true, new_gen));
                }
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

    #[test]
    fn test_construct_valid() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        assert_eq!(store.max_size(), 100);
        // empty store: is_empty is true
        assert!(store.is_empty());
        assert_eq!(store.len(), 0);
    }

    #[test]
    fn test_construct_zero_max_size_rejected() {
        let result = PyIdempotencyStore::new(0, 3600);
        assert!(result.is_err());
    }

    #[test]
    fn test_claim_new_key_succeeds() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let result = store.claim("key1");
        assert!(result.claimed);
        assert!(!result.already_exists);
        assert!(!result.was_completed);
        assert!(result.generation > 0);
    }

    #[test]
    fn test_claim_duplicate_rejected() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r1 = store.claim("shared");
        assert!(r1.claimed);
        let r2 = store.claim("shared");
        assert!(!r2.claimed);
        assert!(r2.already_exists);
        assert!(!r2.was_completed);
    }

    #[test]
    fn test_claim_after_complete_rejected() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r = store.claim("key1");
        assert!(r.claimed);
        let gen = r.generation;
        assert!(store.complete("key1", gen));
        let r2 = store.claim("key1");
        assert!(!r2.claimed);
        assert!(r2.was_completed);
    }

    #[test]
    fn test_complete_wrong_generation_rejected() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r = store.claim("key1");
        assert!(r.claimed);
        // wrong generation
        assert!(!store.complete("key1", r.generation + 1));
        // key still processing
        assert!(store.is_processing("key1"));
    }

    #[test]
    fn test_release_then_reclaim() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r = store.claim("key1");
        assert!(r.claimed);
        store.release("key1", r.generation);
        // After release, key should be claimable again
        let r2 = store.claim("key1");
        assert!(r2.claimed);
        assert!(r2.generation > r.generation);
    }

    #[test]
    fn test_release_wrong_generation_ignored() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r = store.claim("key1");
        assert!(r.claimed);
        // wrong generation: should be silently ignored
        store.release("key1", r.generation + 999);
        // key still exists
        assert!(store.is_seen("key1"));
    }

    #[test]
    fn test_complete_nonexistent_noop() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        assert!(!store.complete("ghost", 1));
    }

    #[test]
    fn test_release_nonexistent_noop() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        store.release("ghost", 1); // should not panic
    }

    #[test]
    fn test_is_seen() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        assert!(!store.is_seen("key1"));
        store.claim("key1");
        assert!(store.is_seen("key1"));
    }

    #[test]
    fn test_is_completed() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r = store.claim("key1");
        assert!(!store.is_completed("key1"));
        store.complete("key1", r.generation);
        assert!(store.is_completed("key1"));
    }

    #[test]
    fn test_is_processing() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        assert!(!store.is_processing("key1"));
        store.claim("key1");
        assert!(store.is_processing("key1"));
    }

    #[test]
    fn test_len_and_clear() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        store.claim("a");
        store.claim("b");
        assert_eq!(store.len(), 2);
        store.clear();
        assert_eq!(store.len(), 0);
    }

    #[test]
    fn test_claim_batch() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let keys: Vec<String> = vec!["a".into(), "b".into(), "c".into()];
        let results = store.claim_batch(keys);
        assert_eq!(results.len(), 3);
        for (_, claimed, gen) in &results {
            assert!(*claimed);
            assert!(*gen > 0);
        }
    }

    #[test]
    fn test_claim_batch_duplicate_rejected() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        store.claim("a");
        let keys: Vec<String> = vec!["a".into(), "b".into()];
        let results = store.claim_batch(keys);
        let (ref key_a, claimed_a, _) = results[0];
        assert_eq!(key_a, "a");
        assert!(!claimed_a, "duplicate 'a' should be rejected");
        let (ref key_b, claimed_b, _) = results[1];
        assert_eq!(key_b, "b");
        assert!(claimed_b, "new 'b' should succeed");
    }

    #[test]
    fn test_complete_batch() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r1 = store.claim("a");
        let r2 = store.claim("b");
        let count = store.complete_batch(vec![
            ("a".into(), r1.generation),
            ("b".into(), r2.generation),
            ("c".into(), 999), // nonexistent
        ]);
        assert_eq!(count, 2);
        assert!(store.is_completed("a"));
        assert!(store.is_completed("b"));
    }

    #[test]
    fn test_release_batch() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        let r1 = store.claim("a");
        let r2 = store.claim("b");
        store.release_batch(vec![
            ("a".into(), r1.generation),
            ("b".into(), r2.generation),
        ]);
        assert_eq!(store.len(), 0);
    }

    #[test]
    fn test_is_seen_batch() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        store.claim("a");
        store.claim("b");
        let results = store.is_seen_batch(vec!["a".into(), "b".into(), "c".into()]);
        assert!(results["a"]);
        assert!(results["b"]);
        assert!(!results["c"]);
    }

    #[test]
    fn test_ttl_expired_allows_reclaim() {
        // ttl_seconds=0 means immediate expiry
        let store = PyIdempotencyStore::new(100, 0).unwrap();
        let r = store.claim("key1");
        assert!(r.claimed);
        // TTL=0: entry is already expired, reclaim should succeed
        let r2 = store.claim("key1");
        assert!(r2.claimed);
        assert!(r2.generation > r.generation);
    }

    #[test]
    fn test_stats() {
        let store = PyIdempotencyStore::new(100, 3600).unwrap();
        store.claim("a");
        store.claim("b");
        let r = store.claim("c");
        store.complete("c", r.generation);
        let stats = store.stats();
        assert!(stats["total"] >= 3);
        assert!(stats["completed"] >= 1);
    }

    #[test]
    fn test_force_cleanup() {
        let store = PyIdempotencyStore::new(100, 0).unwrap(); // ttl=0
        store.claim("a");
        store.claim("b");
        assert_eq!(store.len(), 2);
        store.force_cleanup();
        // All entries with ttl=0 should be cleaned up
        assert_eq!(store.len(), 0);
    }
}

