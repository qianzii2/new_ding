# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""JsonFileStorage — JSON 文件持久化存储."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, override

import aiofiles

from corepkg.runtime.ports import Storage


class JsonFileStorage(Storage):
    """基于 JSON 文件的持久化存储."""

    def __init__(self, storage_dir: str = "./data") -> None:
        """Initialize JsonFileStorage.

        Args:
            storage_dir: Directory to store JSON files, defaults to "./data".
        """
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        """Get file path for key.

        Returns:
            Path: Full path to the JSON file for the given key.
        """
        return self.storage_dir / f"{key}.json"

    @override
    async def save(self, key: str, data: Any) -> None:
        """保存数据到文件."""
        path = self._path(key)
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(json.dumps(data, ensure_ascii=False, indent=2))

    @override
    async def load(self, key: str) -> Any | None:
        """Load data from file.

        Returns:
            Loaded data or None if file does not exist.
        """
        path = self._path(key)
        if not path.exists():
            return None
        async with aiofiles.open(path, encoding="utf-8") as f:
            return json.loads(await f.read())


__all__ = ["JsonFileStorage"]
