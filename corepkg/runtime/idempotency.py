# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""幂等存储 - 纯 Python 实现."""

from __future__ import annotations

import time
import threading
from enum import StrEnum
from typing import Any, Protocol


class ClaimState(StrEnum):
    """幂等键状态."""

    PROCESSING = "processing"
    COMPLETED = "completed"


class IdempotencyCache(Protocol):
    """并发安全的幂等状态存储端口."""

    def claim(self, key: str) -> bool:
        """原子占用 key; 已在处理或已完成时返回 False."""
        ...

    def complete(self, key: str) -> None:
        """将已占用 key 标记为成功完成."""
        ...

    def release(self, key: str) -> None:
        """释放失败处理的 key, 使消息可以重试."""
        ...


class InMemoryIdempotencyCache:
    """纯 Python 幂等缓存实现 (dict + 线程锁)."""

    __slots__ = ("_max_size", "_ttl_seconds", "_store", "_lock", "_expires")

    def __init__(
        self,
        *,
        max_size: int = 10_000,
        ttl_s: int = 3600,
    ) -> None:
        self._max_size = max_size
        self._ttl_seconds = ttl_s
        self._store: dict[str, ClaimState] = {}
        self._expires: dict[str, float] = {}
        self._lock = threading.Lock()

    def _gc(self) -> None:
        """清理过期条目."""
        now = time.time()
        expired = [k for k, exp in self._expires.items() if exp <= now]
        for k in expired:
            self._store.pop(k, None)
            self._expires.pop(k, None)

    def claim(self, key: str) -> bool:
        """原子占用 key."""
        with self._lock:
            self._gc()
            if key in self._store:
                return False
            self._store[key] = ClaimState.PROCESSING
            self._expires[key] = time.time() + self._ttl_seconds
            return True

    def complete(self, key: str) -> None:
        """标记完成."""
        with self._lock:
            if key in self._store:
                self._store[key] = ClaimState.COMPLETED

    def release(self, key: str) -> None:
        """释放 key (仅 PROCESSING 状态)."""
        with self._lock:
            if self._store.get(key) == ClaimState.PROCESSING:
                self._store.pop(key, None)
                self._expires.pop(key, None)

    def __contains__(self, key: str) -> bool:
        """测试用: 判断 key 是否在缓存中."""
        with self._lock:
            return key in self._store

    def __len__(self) -> int:
        """测试用: 当前缓存条目数."""
        with self._lock:
            return len(self._store)


__all__ = [
    "ClaimState",
    "IdempotencyCache",
    "InMemoryIdempotencyCache",
]