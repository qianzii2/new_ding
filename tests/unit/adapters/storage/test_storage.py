# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Storage 适配器单元测试."""

from __future__ import annotations

import asyncio
import tempfile
import time
from pathlib import Path
from typing import Any

import msgspec

from adapters.storage.cache import MemoryCache
from adapters.storage.file_storage import JsonFileStorage
from adapters.storage.snapshots import (
    InvalidTableNameError,
    SnapshotMeta,
    SnapshotStore,
    _make_snapshot_name,
    _validate_table_name,
)
from adapters.storage.ttl_cache import TtlCache
from tests.unit.adapters.asserts import (
    expect_equal,
    expect_is_none,
    expect_len,
    expect_not_equal,
    expect_raises,
    expect_true,
)

# ---------------------------------------------------------------------------
# MemoryCache
# ---------------------------------------------------------------------------


class _TestMemoryCache:
    @staticmethod
    async def test_set_and_get() -> None:
        c = MemoryCache()
        await c.set("k", "v")
        v = await c.get("k")
        expect_equal(v, "v")

    @staticmethod
    async def test_get_missing_returns_none() -> None:
        c = MemoryCache()
        v = await c.get("nonexistent")
        expect_is_none(v)

    @staticmethod
    async def test_delete_existing() -> None:
        c = MemoryCache()
        await c.set("k", "v")
        await c.delete("k")
        v = await c.get("k")
        expect_is_none(v)

    @staticmethod
    async def test_delete_missing_no_error() -> None:
        c = MemoryCache()
        await c.delete("nonexistent")

    @staticmethod
    async def test_clear() -> None:
        c = MemoryCache()
        await c.set("a", 1)
        await c.set("b", 2)
        await c.clear()
        expect_len(c, 0)

    @staticmethod
    async def test_len() -> None:
        c = MemoryCache()
        expect_len(c, 0)
        await c.set("k", "v")
        expect_len(c, 1)

    @staticmethod
    async def test_overwrite() -> None:
        c = MemoryCache()
        await c.set("k", "v1")
        await c.set("k", "v2")
        v = await c.get("k")
        expect_equal(v, "v2")


# ---------------------------------------------------------------------------
# TtlCache — 基础
# ---------------------------------------------------------------------------


class _TestTtlCacheBasics:
    @staticmethod
    async def test_set_and_get() -> None:
        c = TtlCache(default_ttl=3600.0)
        await c.set("k", "v")
        v = await c.get("k")
        expect_equal(v, "v")

    @staticmethod
    async def test_get_missing_returns_none() -> None:
        c = TtlCache()
        v = await c.get("nonexistent")
        expect_is_none(v)

    @staticmethod
    async def test_delete() -> None:
        c = TtlCache()
        await c.set("k", "v")
        await c.delete("k")
        v = await c.get("k")
        expect_is_none(v)

    @staticmethod
    async def test_clear() -> None:
        c = TtlCache()
        await c.set("a", 1)
        await c.set("b", 2)
        await c.clear()
        expect_len(c, 0)

    @staticmethod
    async def test_len() -> None:
        c = TtlCache()
        expect_len(c, 0)
        await c.set("k", "v")
        expect_len(c, 1)


# ---------------------------------------------------------------------------
# TtlCache — TTL 过期
# ---------------------------------------------------------------------------


class _TestTtlCacheExpiry:
    @staticmethod
    async def test_expired_returns_none() -> None:
        c = TtlCache(default_ttl=0.05)
        await c.set("k", "v")
        await asyncio.sleep(0.07)
        v = await c.get("k")
        expect_is_none(v)

    @staticmethod
    async def test_custom_ttl() -> None:
        c = TtlCache(default_ttl=3600.0)
        await c.set("k", "v", ttl=0.05)
        await asyncio.sleep(0.07)
        v = await c.get("k")
        expect_is_none(v)

    @staticmethod
    async def test_stats_on_hit() -> None:
        c = TtlCache()
        await c.set("k", "v")
        await c.get("k")
        stats = c.get_stats()
        expect_equal(stats.hits, 1)
        expect_equal(stats.misses, 0)

    @staticmethod
    async def test_stats_on_miss() -> None:
        c = TtlCache()
        await c.get("nonexistent")
        stats = c.get_stats()
        expect_equal(stats.misses, 1)

    @staticmethod
    async def test_stats_on_ttl_eviction() -> None:
        c = TtlCache(default_ttl=0.05)
        await c.set("k", "v")
        await asyncio.sleep(0.07)
        await c.get("k")
        stats = c.get_stats()
        expect_equal(stats.evictions_ttl, 1)
        expect_equal(stats.misses, 1)


# ---------------------------------------------------------------------------
# TtlCache — LRU 驱逐
# ---------------------------------------------------------------------------


class _TestTtlCacheLru:
    @staticmethod
    async def test_lru_eviction_removes_least_recently_used() -> None:
        c = TtlCache(max_size=3)
        for i in range(3):
            await c.set(f"k{i}", f"v{i}")
        # k0 被访问后, k1 成为 LRU
        await c.get("k0")
        # 添加 k3,应驱逐 k1
        await c.set("k3", "v3")
        v1 = await c.get("k1")
        v0 = await c.get("k0")
        v3 = await c.get("k3")
        expect_is_none(v1, "k1 是 LRU,应被驱逐")
        expect_equal(v0, "v0", "k0 被访问过,不应被驱逐")
        expect_equal(v3, "v3", "k3 新写入,不应被驱逐")

    @staticmethod
    async def test_lru_eviction_stats() -> None:
        c = TtlCache(max_size=2)
        await c.set("a", 1)
        await c.set("b", 2)
        await c.get("a")
        await c.set("c", 3)
        stats = c.get_stats()
        expect_equal(stats.evictions_lru, 1)

    @staticmethod
    async def test_unlimited_max_size_no_eviction() -> None:
        c = TtlCache(max_size=None)
        for i in range(100):
            await c.set(f"k{i}", f"v{i}")
        expect_len(c, 100)


# ---------------------------------------------------------------------------
# TtlCache — Hook(通过 add_hook 注册)
# ---------------------------------------------------------------------------


class _TestTtlCacheHooks:
    @staticmethod
    async def test_before_set_hook_modifies_key_value() -> None:
        c = TtlCache()

        class Hook:
            async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
                return (key.upper(), f"modified_{value}")

            async def on_after_get(self, key: str, value: Any) -> Any | None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        c.add_hook(Hook())
        await c.set("k", "original")
        v = await c.get("K")
        expect_equal(v, "modified_original")

    @staticmethod
    async def test_before_set_hook_returns_none_keeps_original() -> None:
        """on_before_set 返回 None 表示不替换 key/value(保持原样)."""
        c = TtlCache()

        class Hook:
            async def on_before_set(self, key: str, value: Any) -> None:
                return None

            async def on_after_get(self, key: str, value: Any) -> Any | None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        c.add_hook(Hook())
        await c.set("k", "v")
        v = await c.get("k")
        expect_equal(v, "v", "返回 None 时保持原值不变")

    @staticmethod
    async def test_after_get_hook_returns_none_does_not_simulate_miss() -> None:
        """on_after_get 返回 None 表示未介入,返回原 entry 值."""
        c = TtlCache()
        await c.set("k", "original")

        class Hook:
            async def on_before_set(self, key: str, value: Any) -> None:
                return None

            async def on_after_get(self, key: str, value: Any) -> None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        c.add_hook(Hook())
        v = await c.get("k")
        expect_equal(v, "original", "返回 None 时返回 entry 原值")

    @staticmethod
    async def test_after_get_hook_replaces_value() -> None:
        c = TtlCache()
        await c.set("k", "original")

        class Hook:
            async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
                return None

            async def on_after_get(self, key: str, value: Any) -> Any | None:
                return "replaced"

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        c.add_hook(Hook())
        v = await c.get("k")
        expect_equal(v, "replaced")

    @staticmethod
    async def test_after_get_hook_returns_none_keeps_entry_value() -> None:
        """on_after_get 返回 None 表示未介入,返回原 entry 值."""
        c = TtlCache()
        await c.set("k", "original")

        class Hook:
            async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
                return None

            async def on_after_get(self, key: str, value: Any) -> None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        c.add_hook(Hook())
        v = await c.get("k")
        expect_equal(v, "original", "返回 None 时返回 entry 原值")

    @staticmethod
    async def test_evict_hook_called_on_delete() -> None:
        c = TtlCache()
        evicted: list[str] = []

        class Hook:
            async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
                return None

            async def on_after_get(self, key: str, value: Any) -> Any | None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                evicted.append(f"{key}:{reason}")

        c.add_hook(Hook())
        await c.set("k", "v")
        await c.delete("k")
        expect_equal(evicted, ["k:manual"])

    @staticmethod
    async def test_multiple_hooks_chained() -> None:
        c = TtlCache()
        order: list[str] = []

        class Hook1:
            async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
                order.append("hook1")
                return (key + "_1", value)

            async def on_after_get(self, key: str, value: Any) -> Any | None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        class Hook2:
            async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
                order.append("hook2")
                return (key + "_2", value)

            async def on_after_get(self, key: str, value: Any) -> Any | None:
                return None

            async def on_evict(self, key: str, value: Any, reason: str) -> None:
                pass

        c.add_hook(Hook1())
        c.add_hook(Hook2())
        await c.set("k", "v")
        v = await c.get("k_1_2")
        expect_equal(v, "v")
        expect_equal(order, ["hook1", "hook2"])


# ---------------------------------------------------------------------------
# TtlCache — 构造函数回调参数(向后兼容)
# ---------------------------------------------------------------------------


class _TestTtlCacheConstructorCallbacks:
    @staticmethod
    async def test_on_before_set_constructor_callback() -> None:
        async def cb(key: str, value: Any) -> tuple[str, Any] | None:  # ruff: ignore[unused-async]
            return (key.upper(), f"cb_{value}")

        c = TtlCache(on_before_set=cb)
        await c.set("k", "original")
        v = await c.get("K")
        expect_equal(v, "cb_original")

    @staticmethod
    async def test_on_after_get_constructor_callback() -> None:
        async def cb(_: str, _2: Any) -> Any:  # ruff: ignore[unused-async]
            return "cb_replaced"

        c = TtlCache(on_after_get=cb)
        await c.set("k", "original")
        v = await c.get("k")
        expect_equal(v, "cb_replaced")

    @staticmethod
    async def test_on_evict_constructor_callback() -> None:
        evicted: list[str] = []

        async def cb(key: str, value: Any, reason: str) -> None:  # ruff: ignore[unused-async]
            evicted.append(f"{key}:{reason}")

        c = TtlCache(on_evict=cb)
        await c.set("k", "v")
        await c.delete("k")
        expect_equal(evicted, ["k:manual"])


# ---------------------------------------------------------------------------
# TtlCache — 默认回调 Fallback(P0 修复验证)
# ---------------------------------------------------------------------------


class _TestTtlCacheDefaultCallbacks:
    @staticmethod
    async def test_no_callback_still_works() -> None:
        c = TtlCache()
        await c.set("k", "v")
        v = await c.get("k")
        expect_equal(v, "v")

    @staticmethod
    async def test_no_callback_evict_does_not_raise() -> None:
        c = TtlCache(default_ttl=0.01)
        await c.set("k", "v")
        await asyncio.sleep(0.02)
        v = await c.get("k")
        expect_is_none(v)

    @staticmethod
    async def test_after_get_default_returns_none_no_exception() -> None:
        c = TtlCache()
        await c.set("k", "v")
        v = await c.get("k")
        expect_equal(v, "v")


# ---------------------------------------------------------------------------
# JsonFileStorage — 基础
# ---------------------------------------------------------------------------


class _TestJsonFileStorage:
    @staticmethod
    async def test_save_and_load() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            await fs.save("key1", {"a": 1})
            v = await fs.load("key1")
            expect_equal(v, {"a": 1})

    @staticmethod
    async def test_load_missing_returns_none() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            v = await fs.load("nonexistent")
            expect_is_none(v)

    @staticmethod
    async def test_delete_removes_file() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            await fs.save("k", "v")
            await fs.delete("k")
            v = await fs.load("k")
            expect_is_none(v)

    @staticmethod
    async def test_delete_nonexistent_no_error() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            await fs.delete("nonexistent")

    @staticmethod
    async def test_json_round_trip_from_disk() -> None:
        """验证写入磁盘的 JSON 文件能被外部工具正常解析.

        早期实现期望 ``json.dumps(indent=2)`` 风格的格式化输出; 后来切到
        ``msgspec.json.encode`` (无 indent), 但单测没同步更新, 留下
        ``expect_true("\\n" in text, ...)`` 这种依赖 pretty-printed 的死断言.
        这里改成"从磁盘读回 JSON 能被 msgspec 解码", 更直接地验证正确性.

        性能上 msgspec 编/解码比 stdlib json 快一个数量级, 这个测试是
        correctness 测试, 不再断言格式.
        """
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            await fs.save("k", {"x": 1})
            path = Path(td) / "k.json"
            text = path.read_text(encoding="utf-8")
            expect_equal(msgspec.json.decode(text), {"x": 1})

    @staticmethod
    async def test_atomic_write_leaves_no_tmp_on_success() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            await fs.save("k", "v")
            tmp_files = list(Path(td).glob("*.tmp"))
            expect_len(tmp_files, 0)


# ---------------------------------------------------------------------------
# JsonFileStorage — Hook(通过 add_hook 注册)
# ---------------------------------------------------------------------------


class _TestJsonFileStorageHooks:
    @staticmethod
    async def test_before_save_hook_modifies_data() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)

            class Hook:
                async def on_before_save(self, key: str, data: Any) -> tuple[str, Any] | None:
                    return (key, {"wrapped": data})

                async def on_after_save(self, key: str, data: Any) -> None:
                    pass

            fs.add_hook(Hook())
            await fs.save("k", "v")
            v = await fs.load("k")
            expect_equal(v, {"wrapped": "v"})

    @staticmethod
    async def test_before_save_hook_returns_none_keeps_original() -> None:
        """on_before_save 返回 None 表示不替换 key/data(保持原样)."""
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)

            class Hook:
                async def on_before_save(self, key: str, data: Any) -> None:
                    return None

                async def on_after_save(self, key: str, data: Any) -> None:
                    pass

            fs.add_hook(Hook())
            await fs.save("k", "v")
            v = await fs.load("k")
            expect_equal(v, "v", "返回 None 时保持原 key/data 不变")

    @staticmethod
    async def test_after_save_hook_called() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            called: list[str] = []

            class Hook:
                async def on_before_save(self, key: str, data: Any) -> tuple[str, Any] | None:
                    return None

                async def on_after_save(self, key: str, data: Any) -> None:
                    called.append(key)

            fs.add_hook(Hook())
            await fs.save("k", "v")
            expect_equal(called, ["k"])


# ---------------------------------------------------------------------------
# JsonFileStorage — 构造函数回调参数(向后兼容)
# ---------------------------------------------------------------------------


class _TestJsonFileStorageConstructorCallbacks:
    @staticmethod
    async def test_on_before_save_constructor_callback() -> None:
        async def cb(key: str, data: Any) -> tuple[str, Any] | None:  # ruff: ignore[unused-async]
            return (key, {"cb": data})

        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td, on_before_save=cb)
            await fs.save("k", "v")
            v = await fs.load("k")
            expect_equal(v, {"cb": "v"})

    @staticmethod
    async def test_on_after_save_constructor_callback() -> None:
        called: list[str] = []

        async def cb(key: str, data: Any) -> None:  # ruff: ignore[unused-async]
            called.append(key)

        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td, on_after_save=cb)
            await fs.save("k", "v")
            expect_equal(called, ["k"])


# ---------------------------------------------------------------------------
# JsonFileStorage — 默认回调 Fallback(P0 修复验证)
# ---------------------------------------------------------------------------


class _TestJsonFileStorageDefaultCallbacks:
    @staticmethod
    async def test_no_callback_still_works() -> None:
        with tempfile.TemporaryDirectory() as td:
            fs = JsonFileStorage(td)
            await fs.save("k", "v")
            v = await fs.load("k")
            expect_equal(v, "v")


# ---------------------------------------------------------------------------
# SnapshotStore — 表名校验(SQL 注入修复验证)
# ---------------------------------------------------------------------------


class _TestSnapshotStoreTableNameValidation:
    @staticmethod
    def test_valid_table_names_pass() -> None:
        for name in ("abc", "ABC", "a_b_c", "a1", "a1b2c3", "_private"):
            _validate_table_name(name)

    @staticmethod
    def test_starts_with_digit_raises() -> None:
        expect_raises(InvalidTableNameError, _validate_table_name, "123abc")

    @staticmethod
    def test_contains_hyphen_raises() -> None:
        expect_raises(InvalidTableNameError, _validate_table_name, "a-b-c")

    @staticmethod
    def test_contains_dot_raises() -> None:
        expect_raises(InvalidTableNameError, _validate_table_name, "a.b.c")

    @staticmethod
    def test_contains_space_raises() -> None:
        expect_raises(InvalidTableNameError, _validate_table_name, "a b c")

    @staticmethod
    def test_empty_raises() -> None:
        expect_raises(InvalidTableNameError, _validate_table_name, "")

    @staticmethod
    def test_sql_injection_pattern_raises() -> None:
        expect_raises(InvalidTableNameError, _validate_table_name, "a; DROP TABLE users;--")


# ---------------------------------------------------------------------------
# SnapshotStore — 快照名唯一性(UUID 修复验证)
# ---------------------------------------------------------------------------


class _TestSnapshotStoreSnapshotNameUniqueness:
    @staticmethod
    def test_same_timestamp_produces_different_names() -> None:
        ts = "2026-01-01T10:00:00.000000"
        name1 = _make_snapshot_name("table1", ts)
        name2 = _make_snapshot_name("table1", ts)
        expect_not_equal(name1, name2, "同一时间戳的两次调用应产生不同快照名")

    @staticmethod
    def test_snapshot_name_contains_table_name_prefix() -> None:
        name = _make_snapshot_name("my_table", "2026-01-01T10:00:00.000000")
        expect_true(name.startswith("my_table_"), f"快照名应以 table_name 开头: {name}")

    @staticmethod
    def test_snapshot_name_prefix_matches_table_name_regex() -> None:
        name = _make_snapshot_name("valid_table", "2026-01-01T10:00:00.000000")
        prefix = name.split("_")[0]
        _validate_table_name(prefix)


# ---------------------------------------------------------------------------
# SnapshotStore — 基础 CRUD
# ---------------------------------------------------------------------------


class _TestSnapshotStore:
    @staticmethod
    async def test_save_and_load_latest() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"id": [1, 2], "name": ["a", "b"]})
            store.save(df, "users", source="test", identity="u1")

            loaded_df, loaded_meta = store.load_latest("users")
            expect_true(loaded_df is not None, "loaded_df is not None")
            expect_true(loaded_meta is not None, "loaded_meta is not None")
            expect_equal(loaded_df.height, 2)
            expect_equal(loaded_meta.source, "test")
            store.close()

    @staticmethod
    async def test_load_latest_returns_none_when_empty() -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df, meta = store.load_latest("nonexistent")
            expect_is_none(df)
            expect_is_none(meta)
            store.close()

    @staticmethod
    async def test_load_latest_with_limit() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"id": [1, 2, 3, 4, 5]})
            store.save(df, "items", source="test", identity="u1")
            loaded_df, _ = store.load_latest("items", limit=2)
            expect_true(loaded_df is not None, "loaded_df is not None")
            expect_equal(loaded_df.height, 2)
            store.close()

    @staticmethod
    async def test_load_latest_limit_zero_raises() -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            expect_raises(ValueError, store.load_latest, "t", None, 0)
            store.close()

    @staticmethod
    async def test_load_latest_filter_by_source() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"v": [1]})
            store.save(df, "items", source="src_a", identity="u1")
            time.sleep(0.01)
            store.save(df, "items", source="src_b", identity="u1")
            loaded_df, loaded_meta = store.load_latest("items", source="src_b")
            expect_true(loaded_df is not None, "loaded_df is not None")
            expect_equal(loaded_meta.source, "src_b")
            store.close()

    @staticmethod
    async def test_load_range() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"v": [1]})
            store.save(df, "events", source="test", identity="u1")
            results = store.load_range("events", "2020-01-01", "2030-01-01")
            expect_len(results, 1)
            store.close()

    @staticmethod
    async def test_list_tables() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"v": [1]})
            store.save(df, "table_a", source="test", identity="u1")
            store.save(df, "table_b", source="test", identity="u1")
            tables = store.list_tables()
            expect_true("table_a" in tables, '"table_a" in tables')
            expect_true("table_b" in tables, '"table_b" in tables')
            store.close()

    @staticmethod
    async def test_list_snapshots() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"v": [1]})
            store.save(df, "items", source="test", identity="u1")
            time.sleep(0.01)
            store.save(df, "items", source="test", identity="u1")
            metas = store.list_snapshots("items")
            expect_len(metas, 2)
            store.close()

    @staticmethod
    async def test_context_manager() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            with SnapshotStore(str(db_path)) as store:
                df = pl.DataFrame({"v": [1]})
                store.save(df, "items", source="test", identity="u1")
            expect_is_none(store._con)


# ---------------------------------------------------------------------------
# SnapshotStore — invalid table_name 参数拒绝
# ---------------------------------------------------------------------------


class _TestSnapshotStoreInjectionRejection:
    @staticmethod
    async def test_save_rejects_invalid_table_name() -> None:
        import polars as pl

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            df = pl.DataFrame({"v": [1]})
            expect_raises(InvalidTableNameError, store.save, df, "123bad", "src", "id")
            store.close()

    @staticmethod
    async def test_load_latest_rejects_invalid_table_name() -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            expect_raises(InvalidTableNameError, store.load_latest, "a-b-c")
            store.close()

    @staticmethod
    async def test_load_range_rejects_invalid_table_name() -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            expect_raises(
                InvalidTableNameError, store.load_range, "a;b", "2020-01-01", "2030-01-01"
            )
            store.close()

    @staticmethod
    async def test_list_snapshots_rejects_invalid_table_name() -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "snapshots.db"
            store = SnapshotStore(str(db_path))
            expect_raises(InvalidTableNameError, store.list_snapshots, "bad table")


# ---------------------------------------------------------------------------
# SnapshotMeta
# ---------------------------------------------------------------------------


class _TestSnapshotMeta:
    @staticmethod
    def test_meta_contains_required_fields() -> None:
        meta = SnapshotMeta(source="src", table_name="t", identity="i")
        expect_equal(meta.source, "src")
        expect_equal(meta.table_name, "t")
        expect_equal(meta.identity, "i")
        expect_true(meta.fetched_at is not None, "meta.fetched_at is not None")

    @staticmethod
    def test_meta_extra_defaults_to_empty_dict() -> None:
        meta = SnapshotMeta(source="s", table_name="t", identity="i")
        expect_equal(meta.extra, {})


# ---------------------------------------------------------------------------
# Aliases
# ---------------------------------------------------------------------------

TestJsonFileStorage = _TestJsonFileStorage
TestJsonFileStorageConstructorCallbacks = _TestJsonFileStorageConstructorCallbacks
TestJsonFileStorageDefaultCallbacks = _TestJsonFileStorageDefaultCallbacks
TestJsonFileStorageHooks = _TestJsonFileStorageHooks
TestMemoryCache = _TestMemoryCache
TestSnapshotMeta = _TestSnapshotMeta
TestSnapshotStore = _TestSnapshotStore
TestSnapshotStoreInjectionRejection = _TestSnapshotStoreInjectionRejection
TestSnapshotStoreSnapshotNameUniqueness = _TestSnapshotStoreSnapshotNameUniqueness
TestSnapshotStoreTableNameValidation = _TestSnapshotStoreTableNameValidation
TestTtlCacheBasics = _TestTtlCacheBasics
TestTtlCacheConstructorCallbacks = _TestTtlCacheConstructorCallbacks
TestTtlCacheDefaultCallbacks = _TestTtlCacheDefaultCallbacks
TestTtlCacheExpiry = _TestTtlCacheExpiry
TestTtlCacheHooks = _TestTtlCacheHooks
TestTtlCacheLru = _TestTtlCacheLru

__all__ = [
    "TestJsonFileStorage",
    "TestJsonFileStorageConstructorCallbacks",
    "TestJsonFileStorageDefaultCallbacks",
    "TestJsonFileStorageHooks",
    "TestMemoryCache",
    "TestSnapshotMeta",
    "TestSnapshotStore",
    "TestSnapshotStoreInjectionRejection",
    "TestSnapshotStoreSnapshotNameUniqueness",
    "TestSnapshotStoreTableNameValidation",
    "TestTtlCacheBasics",
    "TestTtlCacheConstructorCallbacks",
    "TestTtlCacheDefaultCallbacks",
    "TestTtlCacheExpiry",
    "TestTtlCacheHooks",
    "TestTtlCacheLru",
]
