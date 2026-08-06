# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""JsonFileStorage — JSON 文件持久化存储,支持原子写入和 Hook."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Protocol, override

import aiofiles
import msgspec

from corepkg._utils import maybe_await
from corepkg.runtime.ports import Storage


class StorageHook(Protocol):
    """存储钩子协议."""

    async def on_before_save(self, key: str, data: Any) -> tuple[str, Any] | None:
        """保存前回调.

        返回 ``None`` 表示不介入(保持原 key/data 不变)，
        返回 ``(new_key, new_data)`` 元组表示替换 key/data。
        """

    async def on_after_save(self, key: str, data: Any) -> None:
        """保存后回调."""


class JsonFileStorage(Storage):
    """基于 JSON 文件的持久化存储,支持原子写入和 Hook."""

    def __init__(
        self,
        storage_dir: str = "./data",
        on_before_save: Callable[
            [str, Any], Awaitable[tuple[str, Any] | None] | tuple[str, Any] | None
        ]
        | None = None,
        on_after_save: Callable[[str, Any], Awaitable[None] | None] | None = None,
    ) -> None:
        """Initialize JsonFileStorage.

        Args:
            storage_dir: Directory to store JSON files, defaults to "./data".
            on_before_save: 保存前钩子.
            on_after_save: 保存后钩子.
        """
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._hooks: list[StorageHook] = []
        self._lock = asyncio.Lock()

        # 用户在构造时传了回调, 就替换类级默认实现; 不传时仍能 add_hook 实例钩子.
        # 这里直接覆盖实例属性 (而不是 ``getattr(self, "_on_before_save", default)``
        # 那种伪默认机制): 后者默认值其实是类方法引用, 永远拿不到, 是历史遗留.
        self._on_before_save = on_before_save
        self._on_after_save = on_after_save

    async def _default_before_save(self, key: str, data: Any) -> tuple[str, Any]:
        return (key, data)

    async def _default_after_save(self, key: str, data: Any) -> None:
        pass

    def _get_before_save(self) -> Callable[..., Awaitable[tuple[str, Any] | None]]:
        return self._on_before_save or self._default_before_save

    def _get_after_save(self) -> Callable[..., Awaitable[None]]:
        return self._on_after_save or self._default_after_save

    def add_hook(self, hook: StorageHook) -> None:
        """添加钩子实例."""
        self._hooks.append(hook)

    async def _call_before_save(self, key: str, data: Any) -> tuple[str, Any]:
        """执行保存前钩子链.

        钩子可同步可异步, 统一通过 :func:`maybe_await` 适配 --
        历史教训: 早期实现直接 ``await cb(key, data)`` 当 cb 是同步函数时
        TypeError ('object dict can't be used in await expression').
        """
        cb = self._get_before_save()
        result = await maybe_await(cb(key, data))
        if result is not None:
            key, data = result
        for hook in self._hooks:
            res = await maybe_await(hook.on_before_save(key, data))
            if res is not None:
                key, data = res
        return (key, data)

    async def _call_after_save(self, key: str, data: Any) -> None:
        """执行保存后钩子链. 同 _call_before_save, 兼容 sync/async 钩子."""
        for hook in self._hooks:
            await maybe_await(hook.on_after_save(key, data))
        cb = self._get_after_save()
        await maybe_await(cb(key, data))

    def _path(self, key: str) -> Path:
        """Get file path for key.

        Returns:
            Path: Full path to the JSON file for the given key.
        """
        return self.storage_dir / f"{key}.json"

    @override
    async def save(self, key: str, data: Any) -> None:
        """原子写入: 先写 .tmp 再 rename,防止崩溃损坏数据.

        Args:
            key: 存储键.
            data: 要存储的数据.
        """
        key, data = await self._call_before_save(key, data)
        path = self._path(key)
        tmp_path = path.with_suffix(".tmp")

        async with self._lock:
            async with aiofiles.open(tmp_path, "w", encoding="utf-8") as f:
                await f.write(msgspec.json.encode(data).decode())

            os.replace(tmp_path, path)

        await self._call_after_save(key, data)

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
            return msgspec.json.decode(await f.read())

    @override
    async def delete(self, key: str) -> None:
        """删除存储文件."""
        async with self._lock:
            path = self._path(key)
            if path.exists():
                path.unlink()


__all__ = ["JsonFileStorage", "StorageHook"]
