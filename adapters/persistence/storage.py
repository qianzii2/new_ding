"""In-memory 内存实现 (cache + file storage)。"""

import json
from pathlib import Path

import aiofiles

from corepkg.runtime.ports import Cache, Storage


class MemoryCache(Cache):
    def __init__(self) -> None:
        self._cache: dict[str, object] = {}

    async def get(self, key: str):
        return self._cache.get(key)

    async def set(self, key: str, value) -> None:
        self._cache[key] = value

    async def delete(self, key: str) -> None:
        self._cache.pop(key, None)

    async def clear(self) -> None:
        self._cache.clear()

    def __len__(self) -> int:
        return len(self._cache)


class JsonFileStorage(Storage):
    def __init__(self, storage_dir: str = "./data") -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.storage_dir / f"{key}.json"

    async def save(self, key: str, data) -> None:
        path = self._path(key)
        async with aiofiles.open(path, "w", encoding="utf-8") as f:
            await f.write(json.dumps(data, ensure_ascii=False, indent=2))

    async def load(self, key: str):
        path = self._path(key)
        if not path.exists():
            return None
        async with aiofiles.open(path, "r", encoding="utf-8") as f:
            return json.loads(await f.read())


__all__ = ["MemoryCache", "JsonFileStorage"]
