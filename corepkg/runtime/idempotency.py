# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""Idempotency cache - 去重已派发过的 envelope.id.

设计:
- Protocol 让 App 能替换成 Redis / DB 实现, 默认 InMemoryIdempotencyCache.
- TTL 控制 long-tail 不爆内存; max_size 控制硬上限.
- is_seen 不抛异常, mark / forget 幂等.
"""

from __future__ import annotations

import time
from typing import Protocol


class IdempotencyCache(Protocol):
    """幂等去重接口."""

    def is_seen(self, key: str) -> bool:
        """查询 key 是否已被标记.

        Args:
            key: 去重 key (通常为 envelope.id).

        Returns:
            bool: 是否已存在.
        """
        ...

    def mark(self, key: str) -> None:
        """标记 key 已处理.

        Args:
            key: 去重 key.
        """
        ...

    def forget(self, key: str) -> None:
        """移除 key 的去重标记.

        Args:
            key: 去重 key.
        """
        ...


class _InMemoryIdempotencyCache:
    """简单 TTL + size 上限的内存去重.

    Args:
        max_size: 硬上限条目数.
        ttl_s: 条目过期时间 (秒).
    """

    def __init__(self, *, max_size: int = 10_000, ttl_s: int = 3600) -> None:
        self._seen: dict[str, float] = {}
        self._max = max_size
        self._ttl = ttl_s

    def is_seen(self, key: str) -> bool:
        """查询 key 是否已被标记, 顺带 GC.

        Args:
            key: 去重 key.

        Returns:
            bool: 是否已存在.
        """
        self._gc()
        return key in self._seen

    def mark(self, key: str) -> None:
        """标记 key 已处理.

        Args:
            key: 去重 key.
        """
        self._seen[key] = time.time()

    def forget(self, key: str) -> None:
        """移除 key 的去重标记.

        Args:
            key: 去重 key.
        """
        self._seen.pop(key, None)

    def __len__(self) -> int:
        """返回当前缓存条目数.

        Returns:
            int: 缓存条目数.
        """
        return len(self._seen)

    def _gc(self) -> None:
        """清理过期条目, 超过上限时 FIFO 丢弃最旧条目."""
        now = time.time()
        expired = [k for k, t in self._seen.items() if now - t > self._ttl]
        for k in expired:
            del self._seen[k]
        if len(self._seen) > self._max:
            over = len(self._seen) - self._max
            # FIFO drop
            for k in list(self._seen.keys())[:over]:
                del self._seen[k]


InMemoryIdempotencyCache = _InMemoryIdempotencyCache


__all__ = ["IdempotencyCache", "InMemoryIdempotencyCache"]
