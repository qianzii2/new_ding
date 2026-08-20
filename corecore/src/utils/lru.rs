//! corecore LRU 缓存工具。

use std::hash::Hash;

use lru::LruCache;

/// 创建指定容量的 LRU 缓存。`lru 0.12` 要求 `K: Hash + Eq`，因此这里显式标记。
pub fn new_lru_cache<K: Hash + Eq, V>(capacity: usize) -> LruCache<K, V> {
    // `LruCache::new(usize)` 接受 NonZeroUsize；非零时使用，否则用 1 兜底。
    let cap =
        std::num::NonZeroUsize::new(capacity).unwrap_or(std::num::NonZeroUsize::new(1).unwrap());
    LruCache::new(cap)
}

