# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""In-memory 内存实现 (cache + file storage)。."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, override

import aiofiles

from corepkg.runtime.ports import Cache, Storage


class _MemoryCache(Cache):
    """基于 dict 的内存缓存实现。."""

    def __init__(self) -> None:
        self._cache: dict[str, object] = {}

    @override
    async def get(self, key: str) -> Any | None:
        """获取缓存值。.

        Args:
            key: 缓存键.

        Returns:
            Any | None: 缓存值,不存在返回 None.
        """
        return self._cache.get(key)

    @override
    async def set(self, key: str, value: Any) -> None:
        """设置缓存值。.

        Args:
            key: 缓存键.
            value: 缓存值.
        """
        self._cache[key] = value

    @override
    async def delete(self, key: str) -> None:
        """删除缓存值。.

        Args:
            key: 缓存键.
        """
        self._cache.pop(key, None)

    async def clear(self) -> None:
        """清空所有缓存。."""
        self._cache.clear()

    def __len__(self) -> int:
        """Return cache entry count.

        Returns:
            int: 缓存条目数量.
        """
        return len(self._cache)


class _JsonFileStorage(Storage):
    """基于 JSON 文件的持久化存储。."""

    def __init__(self, storage_dir: str = "./data") -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        """Get file path for key.

        Returns:
            Path: JSON 文件路径.
        """
        return self.storage_dir / f"{key}.json"

    @override
    async def save(self, key: str, data: Any) -> None:
        """保存数据到文件。.

        Args:
            key: 存储键.
            data: 要保存的数据.
        """
        path = self._path(key)
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(json.dumps(data, ensure_ascii=False, indent=2))

    @override
    async def load(self, key: str) -> Any | None:
        """从文件加载数据。.

        Args:
            key: 存储键.

        Returns:
            Any | None: 加载的数据,不存在返回 None.
        """
        path = self._path(key)
        if not path.exists():
            return None
        async with aiofiles.open(path, encoding="utf-8") as f:
            return json.loads(await f.read())


JsonFileStorage = _JsonFileStorage
MemoryCache = _MemoryCache


__all__ = ["JsonFileStorage", "MemoryCache"]
