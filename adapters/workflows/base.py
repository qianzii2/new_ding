# Copyright (c) 2026 new_ding contributors. SPDX-License-Identifier: Apache-2.0
"""SagaStore Protocol (PR-14).

Saga 运行期持久化每一步状态(供恢复 / 审计).
接口足够简单,后端可以换 SQLite / Redis / PG.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

# -----------------------------------------------------------------------------
# 异常体系
# -----------------------------------------------------------------------------


class SagaStoreError(Exception):
    """SagaStore 相关错误的基类."""


class SagaNotFoundError(SagaStoreError):
    """Saga 不存在."""

    def __init__(self, saga_id: str) -> None:
        self.saga_id = saga_id
        super().__init__(f"Saga not found: {saga_id}")


class SagaSerializationError(SagaStoreError):
    """Saga 数据序列化/反序列化失败."""

    def __init__(self, saga_id: str, reason: str) -> None:
        self.saga_id = saga_id
        self.reason = reason
        super().__init__(f"Serialization error for saga {saga_id}: {reason}")


@runtime_checkable
class SagaStore(Protocol):
    """Saga step 状态存储."""

    async def put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """Store saga state."""
        ...

    async def get(self, saga_id: str) -> dict[str, Any] | None:
        """Retrieve saga state."""
        ...

    async def list_by_status(self, status: str) -> list[str]:
        """List saga IDs by status (last step status)."""
        ...

    # -------------------------------------------------------------------------
    # 状态快捷查询
    # -------------------------------------------------------------------------

    async def list_running(self) -> list[str]:
        """List saga IDs that are currently running."""
        ...

    async def list_failed(self) -> list[str]:
        """List saga IDs that have failed (any status)."""
        ...

    # -------------------------------------------------------------------------
    # 生命周期管理
    # -------------------------------------------------------------------------

    async def delete(self, saga_id: str) -> bool:
        """Delete saga state. Returns True if deleted, False if not found."""
        ...

    async def exists(self, saga_id: str) -> bool:
        """Check if saga exists."""
        ...

    # -------------------------------------------------------------------------
    # 批量 & 范围操作
    # -------------------------------------------------------------------------

    async def list_by_workflow(self, workflow_name: str) -> list[str]:
        """List saga IDs by workflow name."""
        ...

    async def list_by_workflow_and_status(
        self,
        workflow_name: str,
        status: str,
    ) -> list[str]:
        """List saga IDs by workflow name AND last step status.

        Enables single-DB-query filtering without N+1 round-trips.
        """
        ...

    async def list_by_time_range(
        self,
        start: float,
        end: float,
        *,
        workflow_name: str | None = None,
        status: str | None = None,
    ) -> list[str]:
        """List saga IDs within a time range (by updated_at BETWEEN start AND end).

        All arguments are passed as UNIX timestamps (float) for engine-level filtering.
        This avoids the full-table scan required by list_recent + in-memory filter.
        """
        ...

    async def list_recent(self, limit: int = 100) -> list[str]:
        """List recent saga IDs (by updated_at DESC)."""
        ...

    async def cleanup(self, max_age_seconds: int) -> int:
        """Remove sagas older than max_age_seconds. Returns count removed."""
        ...


# -----------------------------------------------------------------------------
# Hook 协议 - 用于扩展 SagaStore 行为
# -----------------------------------------------------------------------------


class SagaStoreHook(Protocol):
    """SagaStore 生命周期钩子."""

    async def before_put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """Called before put()."""
        ...

    async def after_put(
        self,
        saga_id: str,
        workflow_name: str,
        steps: list[dict[str, Any]],
    ) -> None:
        """Called after put() succeeds."""
        ...


__all__ = [
    "SagaNotFoundError",
    "SagaSerializationError",
    "SagaStore",
    "SagaStoreError",
    "SagaStoreHook",
]
