# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""
Corecore 适配层 - idempotency 模块

当 corecore Rust 扩展可用时，使用 Rust 后端加速；
否则回退到纯 Python 实现。

注意：
- Rust 导出的类名带有 Py 前缀（如 PyIdempotencyStore），Python 适配层会去掉前缀
- IdempotencyStore.claim() 返回的 generation 是 fencing token，
  complete/release 时需要原样传入以防止误操作
"""

from __future__ import annotations

from typing import TYPE_CHECKING

# 尝试导入 Rust 扩展
_RUST_AVAILABLE = False
try:
    from corecore import (
        PyIdempotencyStore as _RustIdempotencyStore,
        create_idempotency_store as _create_idempotency_store,
    )
    _RUST_AVAILABLE = True
except ImportError:
    pass

if TYPE_CHECKING:
    pass


# 如果 Rust 可用，使用工厂函数创建实例
if _RUST_AVAILABLE:
    IdempotencyStore = _RustIdempotencyStore

    def create_store(*, max_size: int = 10_000, ttl_seconds: int = 3600) -> _RustIdempotencyStore:
        """创建幂等存储.

        Args:
            max_size: 最大条目数，超过时 LRU 淘汰 completed 条目
            ttl_seconds: 条目存活时间（秒）

        Returns:
            IdempotencyStore 实例
        """
        return _create_idempotency_store(max_size=max_size, ttl_seconds=ttl_seconds)

else:
    # Python 回退：使用原始的 InMemoryIdempotencyCache
    from .idempotency import InMemoryIdempotencyCache as IdempotencyStore

    def create_store(*, max_size: int = 10_000, ttl_seconds: int = 3600) -> IdempotencyStore:
        """创建幂等存储."""
        return IdempotencyCache(max_size=max_size, ttl_s=ttl_seconds)


__all__ = [
    "IdempotencyStore",
    "create_store",
    "RUST_AVAILABLE",
]

RUST_AVAILABLE = _RUST_AVAILABLE
