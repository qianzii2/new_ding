# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TtlCache - 带 TTL 和 Hook 的内存缓存 (corecore 加速版).

性能关键路径(无 hook 时)在 corecore Rust 实现(lru + ahash + parking_lot)。
当注册了 async hooks 时，自动退回纯 Python 实现，因为 Rust 无法 await Python 协程。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, override

# corecore Rust 实现(无 hook 路径)
from corecore import CacheStats as _RustCacheStats
from corecore import TtlCache as _RustTtlCache
from corepkg.runtime.ports import Cache

__all__ = [
    "CacheEntry",
    "CacheHook",
    "CacheStats",
    "TtlCache",
]


@dataclass
class CacheStats:
    """缓存统计."""

    hits: int = 0
    misses: int = 0
    evictions_ttl: int = 0
    evictions_lru: int = 0
    evictions_manual: int = 0
    sets: int = 0
    deletes: int = 0
    size: int = 0
    max_size: int = 0


@dataclass
class CacheEntry:
    """缓存条目."""

    value: Any
    expires_at: float
    access_count: int = 0
    last_access: float = field(default_factory=time.time)


class CacheHook:
    """缓存钩子协议(保留旧接口)。"""

    async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
        """保存前回调。返回 None 表示不介入。"""

    async def on_after_get(self, key: str, value: Any) -> Any | None:
        """获取后回调。返回 None 表示不介入。"""

    async def on_evict(self, key: str, value: Any, reason: str) -> None:
        """驱逐时回调。reason: 'ttl' | 'lru' | 'manual'."""


def _is_async(func: Any) -> bool:
    """检测函数是否为 async(普通函数或 callable 对象)。"""
    if asyncio.iscoroutinefunction(func):
        return True
    # callable 对象：检测类的 __call__ 是否定义为 coroutine function

    # 此处探测的是 type(func).__call__(class 层级)，非 hasattr 模式，
    # 使用 getattr(type, ...) 是为了在类型上而不是实例上做检查。
    cls_call = getattr(type(func), "__call__", None)  # ruff: ignore[unreliable-callable-check]
    return bool(cls_call is not None and asyncio.iscoroutinefunction(cls_call))


class _PythonCache:
    """纯 Python TtlCache 实现(当有 async hooks 时使用)。"""

    def __init__(
        self,
        default_ttl: float = 3600.0,
        max_size: int | None = 1000,
        on_before_set: Any | None = None,
        on_after_get: Any | None = None,
        on_evict: Any | None = None,
    ) -> None:
        self._cache: dict[str, CacheEntry] = {}
        self._default_ttl = default_ttl
        self._max_size = max_size or 0
        self._on_before_set = on_before_set
        self._on_after_get = on_after_get
        self._on_evict = on_evict
        self._hooks: list[CacheHook] = []
        self.stats = CacheStats()

    def add_hook(self, hook: CacheHook) -> None:
        self._hooks.append(hook)

    def _now(self) -> float:
        return time.time()

    async def _call_before_set(self, key: str, value: Any) -> tuple[str, Any]:
        result = await self._on_before_set(key, value) if self._on_before_set else None
        if result is not None:
            key, value = result
        for h in self._hooks:
            res = await h.on_before_set(key, value)
            if res is not None:
                key, value = res
        return key, value

    async def _call_after_get(self, key: str, value: Any) -> Any | None:
        for h in self._hooks:
            res = await h.on_after_get(key, value)
            if res is not None:
                return res
        if self._on_after_get:
            return await self._on_after_get(key, value)
        return None

    async def _call_evict(self, key: str, value: Any, reason: str) -> None:
        for h in self._hooks:
            await h.on_evict(key, value, reason)
        if self._on_evict:
            await self._on_evict(key, value, reason)

    async def _evict_lru(self) -> None:
        while self._max_size > 0 and len(self._cache) >= self._max_size:
            lru_key = min(
                self._cache, key=lambda k: (self._cache[k].last_access, self._cache[k].access_count)
            )
            entry = self._cache.pop(lru_key)
            self.stats.evictions_lru += 1
            await self._call_evict(lru_key, entry.value, "lru")

    async def _evict_expired(self) -> None:
        now = self._now()
        expired = [k for k, v in self._cache.items() if v.expires_at <= now]
        for key in expired:
            entry = self._cache.pop(key)
            self.stats.evictions_ttl += 1
            await self._call_evict(key, entry.value, "ttl")

    async def get(self, key: str) -> Any | None:
        entry = self._cache.get(key)
        if entry is None:
            self.stats.misses += 1
            return None
        if entry.expires_at <= self._now():
            del self._cache[key]
            self.stats.evictions_ttl += 1
            self.stats.misses += 1
            await self._call_evict(key, entry.value, "ttl")
            return None
        entry.access_count += 1
        entry.last_access = self._now()
        self.stats.hits += 1
        override = await self._call_after_get(key, entry.value)
        if override is not None:
            return override
        return entry.value

    async def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        key, value = await self._call_before_set(key, value)
        await self._evict_expired()
        await self._evict_lru()
        expires_at = self._now() + (ttl if ttl is not None else self._default_ttl)
        self._cache[key] = CacheEntry(value=value, expires_at=expires_at)
        self.stats.sets += 1

    async def delete(self, key: str) -> bool:
        if key in self._cache:
            entry = self._cache.pop(key)
            self.stats.deletes += 1
            self.stats.evictions_manual += 1
            await self._call_evict(key, entry.value, "manual")
            return True
        return False

    async def clear(self) -> None:
        self._cache.clear()

    def __len__(self) -> int:
        return len(self._cache)

    def get_stats(self) -> CacheStats:
        s = self.stats
        return CacheStats(
            hits=s.hits,
            misses=s.misses,
            evictions_ttl=s.evictions_ttl,
            evictions_lru=s.evictions_lru,
            evictions_manual=s.evictions_manual,
            sets=s.sets,
            deletes=s.deletes,
            size=len(self._cache),
            max_size=self._max_size,
        )


def _entry_from_rust(rust_value: Any, default_ttl: float) -> CacheEntry:
    """从 Rust 返回值创建 Python CacheEntry.

    注意: Rust 侧 key/value 导出接口不带 expires_at 元信息, 这里只能用
    ``default_ttl`` 近似恢复 (实际原 TTL 不可恢复). 调用方必须把
    ``TtlCache._default_ttl`` 传进来, 避免硬编码 3600 引入隐式不一致.

    切换语义: 调用方是 ``add_hook`` 触发的 Rust -> Python 实现切换, 此时
    已 cache 的条目按新的 ``default_ttl`` 重新计时. 用户感知:
    之前剩余 100s 即将过期的条目, 切换后还有 3600s 才过期. 这是已知的
    近似 (Python fallback 文档明示), 不是 bug.
    """
    return CacheEntry(value=rust_value, expires_at=time.time() + default_ttl)


class TtlCache(Cache):
    """带 TTL 的内存缓存(Rust 加速，无 async hooks 时)。

    当注册了 async hooks 时，退回纯 Python 实现。
    """

    def __init__(
        self,
        default_ttl: float = 3600.0,
        max_size: int | None = 1000,
        on_before_set: Any | None = None,
        on_after_get: Any | None = None,
        on_evict: Any | None = None,
    ) -> None:
        self._default_ttl = default_ttl
        self._max_size = max_size if max_size and max_size > 0 else 0
        self._on_before_set = on_before_set
        self._on_after_get = on_after_get
        self._on_evict = on_evict
        self._hooks: list[CacheHook] = []

        # 检测是否需要 async(任一 hook/callback 是 async 就用 Python)
        needs_python = _is_async(on_before_set) or _is_async(on_after_get) or _is_async(on_evict)

        if needs_python:
            self._use_python = True
            self._py: _PythonCache = _PythonCache(
                default_ttl, max_size, on_before_set, on_after_get, on_evict
            )
            self.stats: CacheStats = self._py.stats
        else:
            self._use_python = False
            self._rust = _RustTtlCache(default_ttl, self._max_size or 1_000_000)
            self.stats = self._to_stats(self._rust.stats())

    def add_hook(self, hook: CacheHook) -> None:
        # 检测 hook 是否包含 async 方法
        hook_before = getattr(hook, "on_before_set", None)
        hook_after = getattr(hook, "on_after_get", None)
        hook_evict = getattr(hook, "on_evict", None)
        needs_python = (
            (hook_before and asyncio.iscoroutinefunction(hook_before))
            or (hook_after and asyncio.iscoroutinefunction(hook_after))
            or (hook_evict and asyncio.iscoroutinefunction(hook_evict))
        )

        if needs_python and not self._use_python:
            # 切换到 Python 实现前，先把 Rust 数据同步过来
            self._use_python = True
            self._py = _PythonCache(
                self._default_ttl,
                self._max_size or None,
                self._on_before_set,
                self._on_after_get,
                self._on_evict,
            )
            # 同步已有 hooks
            for h in self._hooks:
                self._py.add_hook(h)
            self._py.add_hook(hook)
            self._hooks.append(hook)
            # 同步已有数据(通过 Rust keys() 导出). _rust 是 corecore LruCache
            # 对象, ``.keys()`` 是其公开方法 (非 dict.keys()), ruff SIM118
            # 误报 "Use `key in dict`" -- inline 注释忽略.
            for k in self._rust.keys():  # ruff: ignore[in-dict-keys]
                v = self._rust.get(k)
                if v is not None:
                    self._py._cache[k] = _entry_from_rust(v, self._default_ttl)
            self.stats = self._py.stats
        elif self._use_python:
            self._py.add_hook(hook)
            self._hooks.append(hook)
        else:
            self._rust.add_before_set_hook(hook)
            self._rust.add_after_get_hook(hook)
            self._rust.add_evict_hook(hook)
            self._hooks.append(hook)

    def _to_stats(self, rs: _RustCacheStats) -> CacheStats:
        return CacheStats(
            hits=rs.hits,
            misses=rs.misses,
            evictions_ttl=rs.evictions_ttl,
            evictions_lru=rs.evictions_lru,
            evictions_manual=rs.evictions_manual,
            sets=rs.sets,
            deletes=rs.deletes,
            size=rs.size,
            max_size=rs.max_size,
        )

    def _refresh_stats(self) -> None:
        if self._use_python:
            self.stats = self._py.stats
        else:
            self.stats = self._to_stats(self._rust.stats())

    @override
    async def get(self, key: str) -> Any | None:
        if self._use_python:
            result = await self._py.get(key)
        else:
            result = self._rust.get(key)
        self._refresh_stats()
        return result

    @override
    async def set(self, key: str, value: Any, *, ttl: float | None = None) -> None:
        if self._use_python:
            await self._py.set(key, value, ttl)
        else:
            self._rust.set(key, value, ttl or 0.0)
        self._refresh_stats()

    @override
    async def delete(self, key: str) -> None:
        if self._use_python:
            await self._py.delete(key)
        else:
            self._rust.delete(key)
        self._refresh_stats()

    async def clear(self) -> None:
        if self._use_python:
            await self._py.clear()
        else:
            self._rust.clear()
        self._refresh_stats()

    def __len__(self) -> int:
        if self._use_python:
            return len(self._py)
        return len(self._rust)

    def get_stats(self) -> CacheStats:
        return self.stats
