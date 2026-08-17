# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""幂等存储 - 纯 Rust 实现.

本模块完全依赖 corecore Rust 扩展,不包含任何 Python fallback.
如果 corecore 未正确编译,导入此模块将失败.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol

# 直接从 corecore 导入 Rust 实现 (如果可用)
try:
    from corecore import create_idempotency_store as _create_idempotency_store
except ImportError:
    _create_idempotency_store = None  # type: ignore[assignment]


def _get_idempotency_store(
    max_size: int,
    ttl_seconds: int,
) -> Any:
    """获取 Rust 实现或 fallback."""
    if _create_idempotency_store is None:
        msg = "corecore Rust 扩展未安装. 请运行 `maturin develop` 或 `maturin build` 编译 corecore."
        raise RuntimeError(msg)
    return _create_idempotency_store(max_size=max_size, ttl_seconds=ttl_seconds)


class ClaimState(StrEnum):
    """幂等键状态.."""

    PROCESSING = "processing"
    COMPLETED = "completed"


class IdempotencyCache(Protocol):
    """并发安全的幂等状态存储端口..

    实现必须保证 claim/complete/release 的原子性.
    """

    def claim(self, key: str) -> bool:
        """原子占用 key;已在处理或已完成时返回 False.."""
        ...

    def complete(self, key: str) -> None:
        """将已占用 key 标记为成功完成.."""
        ...

    def release(self, key: str) -> None:
        """释放失败处理的 key,使消息可以重试.."""
        ...


# =============================================================================
# Rust IdempotencyStore 适配层
# =============================================================================


class InMemoryIdempotencyCache:
    """Rust IdempotencyStore 的同步兼容包装器.

    解决 API 差异:
    1. Rust claim() 返回 ClaimResult,Python 协议期望 bool.
    2. Rust complete/release 要求 caller 持有 generation,这里在进程内缓存.

    Attributes:
        _store: Rust 幂等存储实现.
        _generations: key -> generation 映射.
    """

    __slots__ = ("_generations", "_store")

    def __init__(
        self,
        *,
        max_size: int = 10_000,
        ttl_s: int = 3600,
    ) -> None:
        self._store = _get_idempotency_store(
            max_size=max_size,
            ttl_seconds=ttl_s,
        )
        # key -> generation. 仅缓存"当前由本进程 claim 的 key"
        self._generations: dict[str, int] = {}

    def claim(self, key: str) -> bool:
        """原子占用 key; 已在处理或已完成时返回 False.

        Args:
            key: 幂等键.

        Returns:
            bool: 是否成功占用.
        """
        result = self._store.claim(key)
        if result.claimed:
            self._generations[key] = result.generation
            return True
        # 未 claim 成功: 不写入 _generations, 避免泄漏.
        # 历史 bug: 之前无论 claimed 与否都写入 _generations[key],
        # 导致 complete()/release() 永远不会被调用时 key 永久残留.
        return False

    def complete(self, key: str) -> None:
        """将已占用 key 标记为成功完成.
        
        使用 pop 而非 get 以确保 _generations 字典不会无限增长.
        历史 bug: 之前用 get 不删除, 导致每个 completed key 永久残留.
        """
        generation = self._generations.pop(key, None)
        if generation is None:
            return
        self._store.complete(key, generation)

    def release(self, key: str) -> None:
        """释放失败处理的 key, 使消息可以重试."""
        generation = self._generations.pop(key, None)
        if generation is None:
            return
        self._store.release(key, generation)

    def __contains__(self, key: str) -> bool:
        """测试用: 判断 key 是否在缓存中.

        Args:
            key: 幂等键.

        Returns:
            bool: key 是否在缓存中.
        """
        return self._store.is_seen(key)

    def __len__(self) -> int:
        """测试用: 当前缓存条目数.

        Returns:
            int: 当前缓存条目数.
        """
        return self._store.len()

    def _gc_locked(self) -> None:
        """测试用: 触发一次 TTL 清理."""
        self._store.force_cleanup()


# 向后兼容别名
IdempotencyStore = InMemoryIdempotencyCache


def create_store(
    *,
    max_size: int = 10_000,
    ttl_seconds: int = 3600,
) -> InMemoryIdempotencyCache:
    """创建幂等存储.

    Args:
        max_size: 最大缓存条目数.
        ttl_seconds: TTL 秒数.

    Returns:
        InMemoryIdempotencyCache: 新创建的缓存实例.
    """
    return InMemoryIdempotencyCache(max_size=max_size, ttl_s=ttl_seconds)


__all__ = [
    "ClaimState",
    "IdempotencyCache",
    "IdempotencyStore",
    "InMemoryIdempotencyCache",
    "create_store",
]
