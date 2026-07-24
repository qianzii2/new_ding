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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_lru_cache() {
        let mut cache: LruCache<i32, i32> = new_lru_cache(3);

        cache.put(1, 10);
        cache.put(2, 20);
        cache.put(3, 30);

        // 不调用 get，确认 4 插入后淘汰的是最早 put 的 key（1）。
        cache.put(4, 40);

        assert!(cache.peek(&1).is_none());
        assert!(cache.peek(&2).is_some());
        assert!(cache.peek(&3).is_some());
        assert!(cache.peek(&4).is_some());
    }
}
