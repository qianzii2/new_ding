# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""FFI 契约测试: TtlCache — 每个 #[pymethod] 至少一条 Python 侧测试。

参照 pydantic-core 模式: Python 直接 import 真实 corecore，不 mock。
"""
from __future__ import annotations

import pytest
from corecore import TtlCache as RustTtlCache


class TestTtlCacheFFIConstruct:
    """构造校验."""

    def test_construct_valid(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        assert len(cache) == 0

    def test_construct_defaults(self):
        cache = RustTtlCache()
        assert len(cache) == 0

    def test_construct_zero_ttl_rejected(self):
        with pytest.raises(ValueError, match="default_ttl_secs"):
            RustTtlCache(default_ttl_secs=0.0, max_size=100)

    def test_construct_zero_max_size_rejected(self):
        with pytest.raises(ValueError, match="max_size"):
            RustTtlCache(default_ttl_secs=3600.0, max_size=0)


class TestTtlCacheFFISetGet:
    """set/get 返回值契约."""

    def test_set_and_get(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("key1", "value1")
        result = cache.get("key1")
        assert result == "value1"

    def test_get_nonexistent_returns_default(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        result = cache.get("nonexistent", default="fallback")
        assert result == "fallback"

    def test_set_overwrites_existing(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("key1", "v1")
        cache.set("key1", "v2")
        assert cache.get("key1") == "v2"

    def test_set_multiple_keys(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.set("c", 3)
        assert len(cache) == 3
        assert cache.get("a") == 1
        assert cache.get("b") == 2
        assert cache.get("c") == 3


class TestTtlCacheFFIDelete:
    """delete 行为."""

    def test_delete_existing(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("key1", "value1")
        assert cache.delete("key1") is True
        assert cache.get("key1", default="MISSING") == "MISSING"

    def test_delete_nonexistent(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        assert cache.delete("ghost") is False


class TestTtlCacheFFIClear:
    """clear 行为."""

    def test_clear(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.clear()
        assert len(cache) == 0


class TestTtlCacheFFIStats:
    """stats 返回字段契约."""

    def test_stats_initial(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        stats = cache.stats()
        assert stats.hits == 0
        assert stats.misses == 0
        assert stats.size == 0
        assert stats.max_size == 100

    def test_stats_after_set(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("a", 1)
        cache.set("b", 2)
        stats = cache.stats()
        assert stats.sets == 2
        assert stats.size == 2

    def test_stats_after_get_hit(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("a", 1)
        cache.get("a")
        stats = cache.stats()
        assert stats.hits == 1

    def test_stats_after_get_miss(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.get("nonexistent")
        stats = cache.stats()
        assert stats.misses == 1


class TestTtlCacheFFIKeys:
    """keys 返回所有 key."""

    def test_keys_empty(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        assert cache.keys() == []

    def test_keys_after_set(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("a", 1)
        cache.set("b", 2)
        keys = cache.keys()
        assert set(keys) == {"a", "b"}

    def test_keys_after_delete(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=100)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.delete("a")
        keys = cache.keys()
        assert keys == ["b"]


class TestTtlCacheFFILRU:
    """LRU 驱逐行为."""

    def test_lru_eviction(self):
        cache = RustTtlCache(default_ttl_secs=3600.0, max_size=3)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.set("c", 3)
        cache.set("d", 4)  # 驱逐最旧的 "a"
        assert cache.get("a", default="EVICTED") == "EVICTED"
        assert cache.get("d") == 4
        stats = cache.stats()
        assert stats.evictions_lru >= 1