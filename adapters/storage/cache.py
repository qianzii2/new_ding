# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""MemoryCache — 进程内内存缓存实现."""

from __future__ import annotations

from typing import Any, override

from corepkg.runtime.ports import Cache


class MemoryCache(Cache):
    """基于 dict 的内存缓存实现."""

    def __init__(self) -> None:
        """Initialize MemoryCache."""
        self._cache: dict[str, Any] = {}

    @override
    async def get(self, key: str) -> Any | None:
        """Get cached value.

        Returns:
            Cached value or None if not found.
        """
        return self._cache.get(key)  # 同步操作；async 签名与 Cache 协议一致

    @override
    async def set(self, key: str, value: Any, *, ttl: float | None = None) -> None:
        """设置缓存值.

        Args:
            key: 缓存键.
            value: 缓存值.
            ttl: 进程内 ``MemoryCache`` 不支持 TTL, 此参数忽略 --
                业务方需要 TTL 时请用 :class:`adapters.storage.ttl_cache.TtlCache`.
        """
        del ttl
        self._cache[key] = value

    @override
    async def delete(self, key: str) -> None:
        """删除缓存值."""
        self._cache.pop(key, None)  # 同步操作；async 签名与 Cache 协议一致

    async def clear(self) -> None:
        """清空所有缓存."""
        self._cache.clear()  # 同步操作；非协议方法，可改为同步

    def __len__(self) -> int:
        """Return cache entry count."""
        return len(self._cache)


__all__ = ["MemoryCache"]
