# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""原子幂等 claim 状态机。"""

from __future__ import annotations

import threading
import time
from enum import StrEnum
from typing import Protocol

# 尝试导入 Rust 加速版本
_RUST_AVAILABLE = False
try:
    from corepkg.runtime.idempotency_corecore import IdempotencyStore as _RustIdempotencyStore

    _RUST_AVAILABLE = True
except ImportError:
    pass


class ClaimState(StrEnum):
    """幂等键状态。

    注意: 这是一个纯状态枚举, 不涉及并发安全. 并发安全由 InMemoryIdempotencyCache
    通过 threading.Lock 保证.
    """

    PROCESSING = "processing"
    COMPLETED = "completed"


class IdempotencyCache(Protocol):
    """并发安全的幂等状态存储端口。

    实现必须保证 claim/complete/release 的原子性, 推荐使用锁或原子操作.
    InMemoryIdempotencyCache 使用 threading.Lock; Rust 版本使用 ArcSwap 等原语.
    """

    def claim(self, key: str) -> bool:
        """原子占用 key；已在处理或已完成时返回 False。"""
        ...

    def complete(self, key: str) -> None:
        """将已占用 key 标记为成功完成。"""
        ...

    def release(self, key: str) -> None:
        """释放失败处理的 key，使消息可以重试。"""
        ...


if _RUST_AVAILABLE:
    InMemoryIdempotencyCache = _RustIdempotencyStore

else:
    class InMemoryIdempotencyCache:  # type: ignore[no-redef]
        """带 TTL 和容量上限的进程内原子幂等存储。

        线程安全: 所有操作都通过 threading.Lock 保护, 即使在 asyncio 多协程
        并发场景下也能正确工作. 注意: asyncio 本身是单线程的, 所以这里用
        threading.Lock 是为了防止在同步代码中调用时产生竞态.
        """

        def __init__(self, *, max_size: int = 10_000, ttl_s: int = 3600) -> None:
            self._entries: dict[str, tuple[ClaimState, float]] = {}
            self._max = max_size
            self._ttl = ttl_s
            self._lock = threading.Lock()

        def claim(self, key: str) -> bool:
            """原子检查并占用 key。"""
            with self._lock:
                self._gc_locked()
                if key in self._entries:
                    return False
                self._entries[key] = (ClaimState.PROCESSING, time.monotonic())
                self._enforce_size_locked()
                return True

        def complete(self, key: str) -> None:
            """仅完成当前存在的 claim。"""
            with self._lock:
                if key in self._entries:
                    self._entries[key] = (ClaimState.COMPLETED, time.monotonic())

        def release(self, key: str) -> None:
            """幂等释放 claim。"""
            with self._lock:
                self._entries.pop(key, None)

        def is_seen(self, key: str) -> bool:
            """兼容只读查询；新代码应使用原子 ``claim``。"""
            with self._lock:
                self._gc_locked()
                return key in self._entries

        def mark(self, key: str) -> None:
            """兼容旧测试，将 key 直接标记为完成。"""
            with self._lock:
                self._entries[key] = (ClaimState.COMPLETED, time.monotonic())
                self._enforce_size_locked()

        def forget(self, key: str) -> None:
            """兼容旧名称，等价于 ``release``。"""
            self.release(key)

        def __len__(self) -> int:
            with self._lock:
                self._gc_locked()
                return len(self._entries)

        def _gc_locked(self) -> None:
            """必须在持有锁时调用."""
            now = time.monotonic()
            expired = [
                key
                for key, (_, timestamp) in self._entries.items()
                if now - timestamp > self._ttl
            ]
            for key in expired:
                del self._entries[key]

        def _enforce_size_locked(self) -> None:
            """必须在持有锁时调用."""
            over = len(self._entries) - self._max
            if over <= 0:
                return
            completed = [
                (key, timestamp)
                for key, (state, timestamp) in self._entries.items()
                if state == ClaimState.COMPLETED
            ]
            candidates = completed or [
                (key, timestamp) for key, (_, timestamp) in self._entries.items()
            ]
            for key, _ in sorted(candidates, key=lambda item: item[1])[:over]:
                self._entries.pop(key, None)


RUST_AVAILABLE = _RUST_AVAILABLE

__all__ = ["ClaimState", "IdempotencyCache", "InMemoryIdempotencyCache", "RUST_AVAILABLE"]
