# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""TtlCache — 带 TTL 和 Hook 的内存缓存."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol

from corepkg.runtime.ports import Cache


@dataclass
class CacheEntry:
    """缓存条目."""

    value: Any
    expires_at: float
    access_count: int = 0
    last_access: float = field(default_factory=time.time)


class CacheHook(Protocol):
    """缓存钩子协议."""

    async def on_before_set(self, key: str, value: Any) -> tuple[str, Any] | None:
        """保存前回调.

        返回 ``None`` 表示不介入（保持原 key/value 不变），
        返回 ``(new_key, new_value)`` 元组表示替换 key/value。
        """

    async def on_after_get(self, key: str, value: Any) -> Any | None:
        """获取后回调.

        返回 ``None`` 表示不介入（返回原 entry 值），
        返回非 ``None`` 表示替换返回值。
        """

    async def on_evict(self, key: str, value: Any, reason: str) -> None:
        """驱逐时回调.reason: 'ttl' | 'lru' | 'manual'."""


@dataclass
class CacheStats:
    """缓存统计."""

    hits: int = 0
    misses: int = 0
    evictions_ttl: int = 0
    evictions_lru: int = 0
    sets: int = 0
    deletes: int = 0


class TtlCache(Cache):
    """带 TTL 的内存缓存,支持 LRU 驱逐和 Hook."""

    def __init__(
        self,
        default_ttl: float = 3600.0,
        max_size: int | None = 1000,
        on_before_set: Callable[[str, Any], Awaitable[tuple[str, Any] | None] | tuple[str, Any] | None] | None = None,
        on_after_get: Callable[[str, Any], Awaitable[Any | None] | Any | None] | None = None,
        on_evict: Callable[[str, Any, str], Awaitable[None] | None] | None = None,
    ) -> None:
        """Initialize TtlCache.

        Args:
            default_ttl: 默认过期时间(秒),默认 1 小时.
            max_size: 最大条目数,超过后按 LRU 驱逐. None 表示无限制.
            on_before_set: 保存前钩子.
            on_after_get: 获取后钩子.
            on_evict: 驱逐时钩子.
        """
        self._cache: dict[str, CacheEntry] = {}
        self._default_ttl = default_ttl
        self._max_size = max_size
        self._lock = asyncio.Lock()
        self._hooks: list[CacheHook] = []

        # NOTE: 即使不传回调参数也要设置实例方法，否则调用时 AttributeError。
        # Hook 链通过 _on_before_set 内部调用 self._hooks 实现，回调参数仅作向后兼容。
        if on_before_set:
            self._on_before_set = on_before_set
        if on_after_get:
            self._on_after_get = on_after_get
        if on_evict:
            self._on_evict = on_evict

        self.stats = CacheStats()

    async def _default_before_set(self, key: str, value: Any) -> tuple[str, Any]:
        return (key, value)

    async def _default_after_get(self, key: str, value: Any) -> Any | None:
        return None

    async def _default_evict(self, key: str, value: Any, reason: str) -> None:
        pass

    def _get_before_set(self) -> Callable[..., Awaitable[tuple[str, Any] | None]]:
        return getattr(self, "_on_before_set", self._default_before_set)

    def _get_after_get(self) -> Callable[..., Awaitable[Any | None]]:
        return getattr(self, "_on_after_get", self._default_after_get)

    def _get_evict(self) -> Callable[..., Awaitable[None]]:
        return getattr(self, "_on_evict", self._default_evict)

    def add_hook(self, hook: CacheHook) -> None:
        """添加钩子实例."""
        self._hooks.append(hook)

    async def _call_before_set(self, key: str, value: Any) -> tuple[str, Any]:
        """执行 before_set 钩子链."""
        cb = self._get_before_set()
        result = await cb(key, value)
        if result is not None:
            key, value = result
        for hook in self._hooks:
            res = await hook.on_before_set(key, value)
            if res is not None:
                key, value = res
        return (key, value)

    async def _call_after_get(self, key: str, value: Any) -> tuple[bool, Any]:
        """执行 after_get 钩子链.

        Returns:
            (intercepted, result): intercepted=True 表示有 hook 或构造函数回调拦截;
            intercepted=False 表示无回调介入,result 无意义.
        """
        for hook in self._hooks:
            result = await hook.on_after_get(key, value)
            if result is not None:
                return (True, result)
        # 构造函数传入的 on_after_get 回调
        cb = self._get_after_get()
        result = await cb(key, value)
        if result is not None:
            return (True, result)
        return (False, None)

    async def _call_evict(self, key: str, value: Any, reason: str) -> None:
        """执行 evict 钩子."""
        for hook in self._hooks:
            await hook.on_evict(key, value, reason)
        cb = self._get_evict()
        await cb(key, value, reason)

    async def _evict_lru(self) -> None:
        """按 LRU 策略驱逐直到容量足够."""
        if self._max_size is None:
            return
        while len(self._cache) >= self._max_size:
            # 在锁内每次只驱逐一个条目,避免 TOCTOU
            lru_key = min(
                self._cache,
                key=lambda k: (self._cache[k].last_access, self._cache[k].access_count),
            )
            entry = self._cache.pop(lru_key)
            self.stats.evictions_lru += 1
            await self._call_evict(lru_key, entry.value, "lru")

    async def _evict_expired(self) -> None:
        """清理过期条目."""
        now = time.time()
        expired = [k for k, v in self._cache.items() if v.expires_at <= now]
        for key in expired:
            entry = self._cache.pop(key)
            self.stats.evictions_ttl += 1
            await self._call_evict(key, entry.value, "ttl")

    @property
    def _now(self) -> float:
        return time.time()

    async def get(self, key: str) -> Any | None:
        """获取缓存值,过期返回 None."""
        async with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                self.stats.misses += 1
                return None

            if entry.expires_at <= self._now:
                del self._cache[key]
                self.stats.evictions_ttl += 1
                self.stats.misses += 1
                await self._call_evict(key, entry.value, "ttl")
                return None

            entry.access_count += 1
            entry.last_access = self._now
            self.stats.hits += 1

        intercepted, override = await self._call_after_get(key, entry.value)
        if intercepted:
            return override
        return entry.value

    async def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        """设置缓存值.

        Args:
            key: 缓存键.
            value: 缓存值.
            ttl: 过期时间(秒),None 使用默认值.
        """
        key, value = await self._call_before_set(key, value)

        async with self._lock:
            await self._evict_expired()
            await self._evict_lru()

            expires_at = self._now + (ttl if ttl is not None else self._default_ttl)
            self._cache[key] = CacheEntry(value=value, expires_at=expires_at)
            self.stats.sets += 1

    async def delete(self, key: str) -> None:
        """删除缓存值."""
        async with self._lock:
            if key in self._cache:
                entry = self._cache.pop(key)
                self.stats.deletes += 1
                await self._call_evict(key, entry.value, "manual")

    async def clear(self) -> None:
        """清空所有缓存."""
        async with self._lock:
            self._cache.clear()

    def __len__(self) -> int:
        """返回缓存条目数."""
        return len(self._cache)

    def get_stats(self) -> CacheStats:
        """返回统计信息."""
        return self.stats


__all__ = ["TtlCache", "CacheHook", "CacheStats", "CacheEntry"]
