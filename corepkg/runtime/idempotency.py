"""Idempotency cache — 去重已派发过的 envelope.id。

设计:
- Protocol 让 App 能替换成 Redis / DB 实现,默认 InMemoryIdempotencyCache。
- TTL 控制 long-tail 不爆内存;max_size 控制硬上限。
- is_seen 不抛异常,mark / forget 幂等。
"""

from __future__ import annotations

import time
from typing import Protocol


class IdempotencyCache(Protocol):
    def is_seen(self, key: str) -> bool: ...
    def mark(self, key: str) -> None: ...
    def forget(self, key: str) -> None: ...


class InMemoryIdempotencyCache:
    """简单 TTL + size 上限的内存去重。"""

    def __init__(self, *, max_size: int = 10_000, ttl_s: int = 3600) -> None:
        self._seen: dict[str, float] = {}
        self._max = max_size
        self._ttl = ttl_s

    def is_seen(self, key: str) -> bool:
        self._gc()
        return key in self._seen

    def mark(self, key: str) -> None:
        self._seen[key] = time.time()

    def forget(self, key: str) -> None:
        self._seen.pop(key, None)

    def __len__(self) -> int:
        return len(self._seen)

    def _gc(self) -> None:
        now = time.time()
        expired = [k for k, t in self._seen.items() if now - t > self._ttl]
        for k in expired:
            del self._seen[k]
        if len(self._seen) > self._max:
            over = len(self._seen) - self._max
            # FIFO drop
            for k in list(self._seen.keys())[:over]:
                del self._seen[k]


__all__ = ["IdempotencyCache", "InMemoryIdempotencyCache"]
